using System.Diagnostics;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using IngestCode.Roslyn;
using Xunit;

namespace IngestCode.Roslyn.Tests;

public sealed class AnalysisTests
{
    private static string Helper => Path.GetFullPath(Path.Combine(AppContext.BaseDirectory,
        "../../../../IngestCode.Roslyn/bin/Debug/net10.0/IngestCode.Roslyn.dll"));

    [Fact]
    public async Task ResolvesOverloadsCrossFileCallsReferencesAndImplementations()
    {
        using var fixture = new Fixture();
        fixture.Write("Sample.csproj", "<Project Sdk=\"Microsoft.NET.Sdk\"><PropertyGroup><TargetFramework>net10.0</TargetFramework><DefineConstants>FEATURE</DefineConstants></PropertyGroup></Project>");
        var a = "namespace N; public interface I { void M(int x); } public partial class C : I { public void M(int x) {} public void M(string x) {} }";
        var b = "namespace N; public partial class C { public void Caller() { var s = \"中 café\"; M(1); M(s); this.Ext(); } } public static class Extensions { public static void Ext(this C c) {} }";
        fixture.Write("A.cs", a);
        fixture.Write("B.cs", b);
        await RunDotnet(fixture.Root, "restore", "Sample.csproj", "-p:NuGetAudit=false");
        var files = new List<FileRequest>
        {
            File("A.cs", a, Symbol("interface", a, "public interface", "interface"), Symbol("class-a", a, "public partial class", "class"),
                Symbol("m-int", a, "public void M(int", "method"), Symbol("m-string", a, "public void M(string", "method"),
                Symbol("i-m", a, "void M(int", "method")),
            File("B.cs", b, Symbol("class-b", b, "public partial class", "class"), Symbol("caller", b, "public void Caller", "method"),
                Symbol("extension", b, "public static void Ext", "method"))
        };
        var response = await Analyze(fixture.Root, files);
        Assert.Equal("complete", response.Status);
        Assert.Single(response.Projects);
        Assert.Contains("FEATURE", response.Projects[0].ConditionalSymbols);
        Assert.Equal("net10.0", response.Projects[0].TargetFramework);
        Assert.Contains(response.Declarations, d => d.SymbolId == "m-int" && d.SemanticId == "M:N.C.M(System.Int32)");
        Assert.Contains(response.Relationships, e => e.Kind == "call" && e.SourceId == "caller" && e.TargetId == "m-int" && e.Resolved);
        Assert.Contains(response.Relationships, e => e.Kind == "call" && e.SourceId == "caller" && e.TargetId == "m-string" && e.Resolved);
        Assert.Contains(response.Relationships, e => e.Kind == "call" && e.TargetId == "extension" && e.Resolved);
        Assert.Contains(response.Relationships, e => e.Kind == "reference" && e.TargetId == "m-int");
        Assert.Contains(response.Relationships, e => e.Kind == "implementation" && e.SourceId == "m-int" && e.TargetId == "i-m");
        var call = response.Relationships.First(e => e.Kind == "call" && e.TargetId == "m-int");
        Assert.Equal("M(1)", Encoding.UTF8.GetString(Encoding.UTF8.GetBytes(b)[call.Range.StartByte..call.Range.EndByte]));
        Assert.DoesNotContain(response.Diagnostics, d => d.Severity == "error");
    }

    [Fact]
    public async Task MissingDependenciesPreserveResolvedCallsAndUnresolvedCandidates()
    {
        using var fixture = new Fixture();
        fixture.Write("Sample.csproj", "<Project Sdk=\"Microsoft.NET.Sdk\"><PropertyGroup><TargetFramework>net10.0</TargetFramework></PropertyGroup><ItemGroup><Reference Include=\"Absent.Library\" /></ItemGroup></Project>");
        var source = "class C { void Good() {} void Caller() { Good(); Missing(); } }";
        fixture.Write("A.cs", source);
        await RunDotnet(fixture.Root, "restore", "Sample.csproj", "-p:NuGetAudit=false");
        var response = await Analyze(fixture.Root, [File("A.cs", source, Symbol("good", source, "void Good", "method"), Symbol("caller", source, "void Caller", "method"))]);
        Assert.Equal("incomplete", response.Status);
        Assert.Contains(response.Diagnostics, d => d.Severity == "error");
        Assert.Contains(response.Relationships, e => e.Kind == "call" && e.TargetId == "good" && e.Resolved);
        Assert.Contains(response.Relationships, e => e.Kind == "call" && !e.Resolved && e.TargetName == "Missing()");
    }

    [Fact]
    public async Task BrokenProjectsAndStandaloneSourcesReportIncompleteCoverage()
    {
        using var fixture = new Fixture();
        fixture.Write("Broken.csproj", "<Project invalid");
        var source = "class C { void M() {} }";
        fixture.Write("A.cs", source);
        var response = await Analyze(fixture.Root, [File("A.cs", source, Symbol("m", source, "void M", "method"))]);
        Assert.Equal("incomplete", response.Status);
        Assert.Contains(response.Diagnostics, d => d.Origin == "msbuild" && d.Severity == "error");
        Assert.Contains(response.Diagnostics, d => d.Path == "A.cs" && d.Message.Contains("syntax-only"));
    }

    [Fact]
    public async Task InvalidProtocolReturnsStructuredUnavailableResponse()
    {
        using var fixture = new Fixture();
        var result = await Invoke(new Request(99, fixture.Root, null, "Debug", null, []));
        Assert.Equal("unavailable", result.Status);
        Assert.Contains(result.Diagnostics, d => d.Message.Contains("protocol"));
    }

    [Fact]
    public async Task InheritedBaseMethodImplementsInterfaceOnDerivedType()
    {
        using var fixture = new Fixture();
        fixture.Write("Sample.csproj", "<Project Sdk=\"Microsoft.NET.Sdk\"><PropertyGroup><TargetFramework>net10.0</TargetFramework></PropertyGroup></Project>");
        var source = "interface I { void M(); } class Base { public void M() {} } class Derived : Base, I {}";
        fixture.Write("A.cs", source);
        await RunDotnet(fixture.Root, "restore", "Sample.csproj", "-p:NuGetAudit=false");
        var response = await Analyze(fixture.Root, [File("A.cs", source,
            Symbol("interface", source, "interface I", "interface"), Symbol("contract", source, "void M", "method"),
            Symbol("base-method", source, "public void M", "method"), Symbol("derived", source, "class Derived", "class"))]);
        Assert.Equal("complete", response.Status);
        Assert.Contains(response.Relationships, e => e.Kind == "implementation" && e.SourceId == "base-method" && e.TargetId == "contract");
    }

    [Fact]
    public void RangesCountUtf8BytesWithCrLfAndBom()
    {
        var source = "\uFEFF// 中\r\nclass Café {}\r\n";
        var range = ByteRange.From(source, new Microsoft.CodeAnalysis.Text.TextSpan(source.IndexOf("class", StringComparison.Ordinal), "class Café {}".Length));
        Assert.Equal(2, range.StartLine);
        Assert.Equal(0, range.StartColumn);
        Assert.Equal("class Café {}", Encoding.UTF8.GetString(Encoding.UTF8.GetBytes(source)[range.StartByte..range.EndByte]));
    }

    [Fact]
    public async Task NameofExpressionsAreNotCallsButMethodsNamedNameofStillAre()
    {
        using var fixture = new Fixture();
        fixture.Write("Sample.csproj", "<Project Sdk=\"Microsoft.NET.Sdk\"><PropertyGroup><TargetFramework>net10.0</TargetFramework></PropertyGroup></Project>");
        var source = "\uFEFFclass Builtin { public string Label() => nameof(Label); public string Label(int x) => \"value\"; } class User { public string nameof(int x) => \"user\"; public string Caller() => nameof(1); }";
        fixture.Write("A.cs", source);
        await RunDotnet(fixture.Root, "restore", "Sample.csproj", "-p:NuGetAudit=false");
        var response = await Analyze(fixture.Root, [File("A.cs", source,
            Symbol("label", source, "public string Label", "method"),
            Symbol("label-int", source, "public string Label(int", "method"),
            Symbol("named", source, "public string nameof", "method"),
            Symbol("caller", source, "public string Caller", "method"))]);
        Assert.True(response.Status == "complete", JsonSerializer.Serialize(response, Program.JsonOptions));
        Assert.DoesNotContain(response.Relationships, e => e.Kind == "call" && e.SourceId == "label");
        Assert.Contains(response.Relationships, e => e.Kind == "call" && e.SourceId == "caller" && e.TargetId == "named" && e.Resolved);
        Assert.Contains(response.Relationships, e => e.Kind == "reference" && e.SourceId == "label" && e.TargetId == "label");
        Assert.Contains(response.Relationships, e => e.Kind == "reference" && e.SourceId == "label" && e.TargetId == "label-int");
    }

    [Fact]
    public async Task ProjectReferencesResolveCallsToIndexedSourceInAnotherAssembly()
    {
        using var fixture = new Fixture();
        Directory.CreateDirectory(Path.Combine(fixture.Root, "Lib"));
        Directory.CreateDirectory(Path.Combine(fixture.Root, "App"));
        fixture.Write("Lib/Lib.csproj", "<Project Sdk=\"Microsoft.NET.Sdk\"><PropertyGroup><TargetFramework>net10.0</TargetFramework></PropertyGroup></Project>");
        fixture.Write("App/App.csproj", "<Project Sdk=\"Microsoft.NET.Sdk\"><PropertyGroup><TargetFramework>net10.0</TargetFramework></PropertyGroup><ItemGroup><ProjectReference Include=\"../Lib/Lib.csproj\" /></ItemGroup></Project>");
        var library = "namespace N; public class A { public static void M() {} }";
        var application = "namespace N; public class B { public void Caller() { A.M(); } }";
        fixture.Write("Lib/A.cs", library);
        fixture.Write("App/B.cs", application);
        await RunDotnet(fixture.Root, "restore", "App/App.csproj", "-p:NuGetAudit=false");
        var response = await Analyze(fixture.Root, [File("Lib/A.cs", library, Symbol("callee", library, "public static void M", "method")),
            File("App/B.cs", application, Symbol("caller", application, "public void Caller", "method"))]);
        Assert.Equal("complete", response.Status);
        Assert.Equal(2, response.Projects.Count);
        Assert.Contains(response.Relationships, e => e.Kind == "call" && e.SourceId == "caller" && e.TargetId == "callee" && e.Resolved);
    }

    private static SyntaxSymbol Symbol(string id, string source, string marker, string kind)
    {
        var start = source.IndexOf(marker, StringComparison.Ordinal);
        Assert.True(start >= 0);
        // For interface methods select the member, not the public class method with the same text.
        return new SyntaxSymbol(id, kind, ByteRange.From(source, new Microsoft.CodeAnalysis.Text.TextSpan(start, marker.Length)));
    }
    private static FileRequest File(string path, string source, params SyntaxSymbol[] symbols) =>
        new(path, Convert.ToHexStringLower(SHA256.HashData(Encoding.UTF8.GetBytes(source))), symbols.ToList());
    private static Task<Analysis> Analyze(string root, List<FileRequest> files) => Invoke(new Request(1, root, null, "Debug", null, files));
    private static async Task<Analysis> Invoke(Request request)
    {
        using var process = new Process { StartInfo = new ProcessStartInfo("dotnet")
        {
            RedirectStandardInput = true, RedirectStandardOutput = true, RedirectStandardError = true,
            WorkingDirectory = request.Root
        } };
        process.StartInfo.ArgumentList.Add(Helper);
        process.Start();
        var output = process.StandardOutput.ReadToEndAsync();
        var errors = process.StandardError.ReadToEndAsync();
        await process.StandardInput.WriteAsync(JsonSerializer.Serialize(request, Program.JsonOptions));
        process.StandardInput.Close();
        await process.WaitForExitAsync().WaitAsync(TimeSpan.FromSeconds(90));
        Assert.True(process.ExitCode == 0, await errors);
        return JsonSerializer.Deserialize<Analysis>(await output, Program.JsonOptions)!;
    }
    private static async Task RunDotnet(string root, params string[] args)
    {
        using var process = new Process { StartInfo = new ProcessStartInfo("dotnet") { WorkingDirectory = root, RedirectStandardOutput = true, RedirectStandardError = true } };
        foreach (var arg in args) process.StartInfo.ArgumentList.Add(arg);
        process.Start();
        var output = process.StandardOutput.ReadToEndAsync();
        var errors = process.StandardError.ReadToEndAsync();
        await process.WaitForExitAsync().WaitAsync(TimeSpan.FromSeconds(90));
        Assert.True(process.ExitCode == 0, (await output) + (await errors));
    }
    private sealed class Fixture : IDisposable
    {
        public string Root { get; } = Path.Combine(Path.GetTempPath(), "ingest-code-test-" + Guid.NewGuid());
        public Fixture() => Directory.CreateDirectory(Root);
        public void Write(string path, string source) => System.IO.File.WriteAllText(Path.Combine(Root, path), source, new UTF8Encoding(false));
        public void Dispose() => Directory.Delete(Root, true);
    }
}
