using System.Collections.Concurrent;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using Microsoft.Build.Locator;
using Microsoft.CodeAnalysis;
using Microsoft.CodeAnalysis.CSharp;
using Microsoft.CodeAnalysis.CSharp.Syntax;
using Microsoft.CodeAnalysis.MSBuild;
using Microsoft.CodeAnalysis.Operations;

namespace IngestCode.Roslyn;

public static class Program
{
    public static readonly JsonSerializerOptions JsonOptions = new()
    {
        PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower,
        PropertyNameCaseInsensitive = false
    };

    public static async Task<int> Main()
    {
        // Register before touching MSBuildWorkspace; loading it earlier loads incompatible MSBuild assemblies.
        if (!MSBuildLocator.IsRegistered) MSBuildLocator.RegisterDefaults();
        Analysis response;
        try
        {
            var request = await JsonSerializer.DeserializeAsync<Request>(Console.OpenStandardInput(), JsonOptions)
                ?? throw new InvalidDataException("Missing request");
            response = await Analyzer.AnalyzeAsync(request);
        }
        catch (Exception exception)
        {
            response = new Analysis { Status = "unavailable" };
            response.Diagnostics.Add(new AnalysisDiagnostic(null, null, "error", exception.Message, "roslyn"));
        }
        await JsonSerializer.SerializeAsync(Console.OpenStandardOutput(), response, JsonOptions);
        return 0;
    }
}

public sealed record Request(int ProtocolVersion, string Root, string? Project, string Configuration,
    string? TargetFramework, List<FileRequest> Files);
public sealed record FileRequest(string Path, string ContentHash, List<SyntaxSymbol> Symbols);
public sealed record SyntaxSymbol(string Id, string Kind, ByteRange DeclarationRange);
public sealed record ByteRange(int StartByte, int EndByte, int StartLine, int EndLine, int StartColumn, int EndColumn)
{
    public static ByteRange From(string source, Microsoft.CodeAnalysis.Text.TextSpan span)
    {
        static (int Bytes, int Line, int Column) Point(string source, int offset)
        {
            var prefix = source.AsSpan(0, offset);
            var bytes = Encoding.UTF8.GetByteCount(prefix);
            var line = 1;
            foreach (var ch in prefix) if (ch == '\n') line++;
            var lastLine = prefix.LastIndexOf('\n');
            var column = Encoding.UTF8.GetByteCount(prefix[(lastLine + 1)..]);
            return (bytes, line, column);
        }
        var start = Point(source, span.Start);
        var end = Point(source, span.End);
        return new ByteRange(start.Bytes, end.Bytes, start.Line, end.Line, start.Column, end.Column);
    }
}
public sealed record AnalysisDiagnostic(string? Path, ByteRange? Range, string Severity, string Message, string Origin);
public sealed record Edge(string Kind, string? SourceId, string? TargetId, string TargetName,
    string Path, ByteRange Range, bool Resolved, string? Reason, string? Project);
public sealed record NonCallRange(string Path, ByteRange Range);
public sealed record Declaration(string SymbolId, string SemanticId, string Project, string Signature);
public sealed record ProjectInfo(string Path, string Name, string? TargetFramework, string Configuration,
    string[] ConditionalSymbols, bool Complete);
public sealed class Analysis
{
    public int ProtocolVersion { get; init; } = 1;
    public string Status { get; set; } = "incomplete";
    public string HelperVersion { get; init; } = "roslyn-helper-v2/5.0.0";
    public List<ProjectInfo> Projects { get; set; } = [];
    public List<Declaration> Declarations { get; set; } = [];
    public List<Edge> Relationships { get; set; } = [];
    public List<NonCallRange> NonCallRanges { get; set; } = [];
    public List<AnalysisDiagnostic> Diagnostics { get; set; } = [];
}

public static class Analyzer
{
    private sealed record IndexedDeclaration(ISymbol Symbol, SyntaxNode Node, string Id, string Path,
        string Source, string Project);
    private sealed record IndexedDocument(Document Document, SyntaxNode Root, SemanticModel Model,
        string Path, string Source, string Project, List<IndexedDeclaration> Declarations);

    public static async Task<Analysis> AnalyzeAsync(Request request)
    {
        if (request.ProtocolVersion != 1) throw new InvalidDataException("Unsupported request protocol version");
        var root = Path.GetFullPath(request.Root);
        if (!Directory.Exists(root)) throw new DirectoryNotFoundException(root);
        var response = new Analysis();
        var workspaceDiagnostics = new ConcurrentQueue<AnalysisDiagnostic>();
        var properties = new Dictionary<string, string> { ["Configuration"] = request.Configuration };
        if (request.TargetFramework is { Length: > 0 }) properties["TargetFramework"] = request.TargetFramework;
        using var workspace = MSBuildWorkspace.Create(properties);
        workspace.LoadMetadataForReferencedProjects = false;
        using var diagnosticRegistration = workspace.RegisterWorkspaceFailedHandler(args => workspaceDiagnostics.Enqueue(new AnalysisDiagnostic(null, null,
            args.Diagnostic.Kind == WorkspaceDiagnosticKind.Failure ? "error" : "warning", args.Diagnostic.Message, "msbuild")));
        var projects = request.Project is { Length: > 0 }
            ? new[] { Path.GetFullPath(request.Project, root) }
            : FindProjects(root).ToArray();
        if (projects.Length == 0)
            response.Diagnostics.Add(new AnalysisDiagnostic(null, null, "warning", "No C# project found; syntax navigation remains available", "msbuild"));
        foreach (var project in projects)
        {
            try
            {
                if (!IsInside(root, project)) throw new InvalidDataException("Selected project must be inside the repository");
                if (project.EndsWith(".sln", StringComparison.OrdinalIgnoreCase) || project.EndsWith(".slnx", StringComparison.OrdinalIgnoreCase))
                    await workspace.OpenSolutionAsync(project);
                else if (!workspace.CurrentSolution.Projects.Any(p => Path.GetFullPath(p.FilePath ?? "") == project))
                    await workspace.OpenProjectAsync(project);
            }
            catch (Exception exception)
            {
                response.Diagnostics.Add(new AnalysisDiagnostic(Relative(root, project), null, "error", exception.Message, "msbuild"));
            }
        }
        var requested = request.Files.ToDictionary(f => f.Path, StringComparer.Ordinal);
        var documents = new List<IndexedDocument>();
        var indexedDeclarations = new List<IndexedDeclaration>();
        foreach (var project in workspace.CurrentSolution.Projects.Where(p => p.Language == LanguageNames.CSharp))
        {
            var projectPath = Relative(root, project.FilePath ?? project.Name);
            var compilation = await project.GetCompilationAsync();
            if (compilation is null)
            {
                response.Diagnostics.Add(new AnalysisDiagnostic(projectPath, null, "error", "No compilation available", "roslyn"));
                continue;
            }
            var compilerErrors = compilation.GetDiagnostics().Where(d => d.Severity == DiagnosticSeverity.Error).ToArray();
            foreach (var diagnostic in compilerErrors)
            {
                var location = diagnostic.Location;
                var source = location.SourceTree?.GetText().ToString();
                response.Diagnostics.Add(new AnalysisDiagnostic(location.SourceTree?.FilePath is { } path ? Relative(root, path) : projectPath,
                    source is null ? null : ByteRange.From(source, location.SourceSpan), "error",
                    $"{diagnostic.Id}: {diagnostic.GetMessage()}", "roslyn"));
            }
            var defines = (project.ParseOptions as CSharpParseOptions)?.PreprocessorSymbolNames.ToArray() ?? [];
            // MSBuild encodes the framework in generated preprocessor symbols. Prefer the explicit selection.
            var framework = request.TargetFramework ?? FrameworkFromSymbols(defines) ?? ReadFramework(project.FilePath);
            response.Projects.Add(new ProjectInfo(projectPath, project.Name, framework, request.Configuration, defines, compilerErrors.Length == 0));
            foreach (var document in project.Documents)
            {
                if (document.FilePath is null || !IsInside(root, document.FilePath)) continue;
                var path = Relative(root, document.FilePath);
                if (!requested.TryGetValue(path, out var file)) continue;
                var bytes = await File.ReadAllBytesAsync(document.FilePath);
                if (!Convert.ToHexStringLower(SHA256.HashData(bytes)).Equals(file.ContentHash, StringComparison.Ordinal))
                {
                    response.Diagnostics.Add(new AnalysisDiagnostic(path, null, "error", "Source changed during analysis", "roslyn"));
                    continue;
                }
                var source = Encoding.UTF8.GetString(bytes);
                var tree = await document.GetSyntaxRootAsync();
                var model = await document.GetSemanticModelAsync();
                if (tree is null || model is null) continue;
                // Roslyn removes a UTF-8 BOM when loading SourceText; account for it in byte positions.
                var offset = source.StartsWith('\uFEFF') ? 3 : 0;
                var text = tree.SyntaxTree.GetText().ToString();
                var declarations = new List<IndexedDeclaration>();
                var byStart = file.Symbols.GroupBy(s => s.DeclarationRange.StartByte).ToDictionary(g => g.Key, g => g.ToList());
                foreach (var node in tree.DescendantNodes().Where(IsDeclaration))
                {
                    var start = Encoding.UTF8.GetByteCount(text.AsSpan(0, node.SpanStart)) + offset;
                    if (!byStart.TryGetValue(start, out var symbols)) continue;
                    var symbol = model.GetDeclaredSymbol(node);
                    if (symbol is null) continue;
                    var syntax = symbols.FirstOrDefault(s => MatchesKind(s.Kind, node));
                    if (syntax is null) continue;
                    var indexed = new IndexedDeclaration(symbol, node, syntax.Id, path, source, projectPath);
                    declarations.Add(indexed);
                    indexedDeclarations.Add(indexed);
                    response.Declarations.Add(new Declaration(syntax.Id, SemanticId(symbol), projectPath, symbol.ToDisplayString(SymbolDisplayFormat.CSharpErrorMessageFormat)));
                }
                documents.Add(new IndexedDocument(document, tree, model, path, source, projectPath, declarations));
            }
        }
        // Bind all documents before resolving edges, so cross-file and overload targets are known.
        var declarationMap = indexedDeclarations.GroupBy(d => BindingKey(d.Symbol))
            .ToDictionary(g => g.Key, g => g.ToArray(), StringComparer.Ordinal);
        string? TargetId(ISymbol symbol, string project) => declarationMap.TryGetValue(BindingKey(symbol), out var declarations)
            ? (declarations.FirstOrDefault(d => d.Project == project) ?? declarations[0]).Id : null;
        foreach (var document in documents)
        {
            string? Owner(SyntaxNode node) => document.Declarations
                .Where(d => d.Node.Span.Contains(node.Span))
                .OrderBy(d => d.Node.Span.Length).FirstOrDefault()?.Id;
            foreach (var node in document.Root.DescendantNodes())
            {
                // nameof has invocation syntax but no runtime callee. Binding must
                // distinguish it from a genuine user method also named nameof.
                if (node is InvocationExpressionSyntax && document.Model.GetOperation(node) is INameOfOperation)
                {
                    var nonCallSpan = node.Span;
                    if (document.Source.StartsWith('\uFEFF')) nonCallSpan = new Microsoft.CodeAnalysis.Text.TextSpan(nonCallSpan.Start + 1, nonCallSpan.Length);
                    response.NonCallRanges.Add(new NonCallRange(document.Path, ByteRange.From(document.Source, nonCallSpan)));
                    continue;
                }
                var kind = node switch
                {
                    InvocationExpressionSyntax or ObjectCreationExpressionSyntax or ImplicitObjectCreationExpressionSyntax
                        or ConstructorInitializerSyntax => "call",
                    SimpleNameSyntax => "reference",
                    _ => null
                };
                if (kind is null) continue;
                var info = document.Model.GetSymbolInfo(node);
                // Preserve failed bindings when compiler evidence or candidates exist,
                // without treating namespace/declaration syntax as unresolved references.
                if (kind == "reference" && info.Symbol is null && info.CandidateSymbols.IsEmpty
                    && !document.Model.GetDiagnostics(node.Span).Any(d => d.Severity == DiagnosticSeverity.Error)) continue;
                // nameof(M) names the method group without selecting an overload.
                // Every bound member is a reference, not a failed invocation.
                var namesMethodGroup = kind == "reference" && info.CandidateReason == CandidateReason.MemberGroup
                    && node.Ancestors().OfType<InvocationExpressionSyntax>()
                        .Any(ancestor => document.Model.GetOperation(ancestor) is INameOfOperation);
                ISymbol?[] targets = info.Symbol is { } bound ? [bound]
                    : namesMethodGroup ? info.CandidateSymbols.Cast<ISymbol?>().ToArray() : [null];
                // ByteRange uses the original bytes, including the BOM.
                var span = node.Span;
                if (document.Source.StartsWith('\uFEFF')) span = new Microsoft.CodeAnalysis.Text.TextSpan(span.Start + 1, span.Length);
                foreach (var target in targets)
                {
                    var targetId = target is null ? null : TargetId(target, document.Project);
                    var reason = target is null ? info.CandidateReason == CandidateReason.None
                        ? "No static target available; dynamic dispatch or missing type/project information"
                        : $"Unresolved binding: {info.CandidateReason}"
                        : targetId is null ? "Resolved external or unindexed target" : null;
                    if (target is IMethodSymbol { IsVirtual: true } || target?.ContainingType?.TypeKind == TypeKind.Interface)
                        reason = "Static target resolved; runtime dispatch may select another implementation";
                    response.Relationships.Add(new Edge(kind, Owner(node), targetId,
                        target?.ToDisplayString(SymbolDisplayFormat.CSharpErrorMessageFormat) ?? node.ToString(),
                        document.Path, ByteRange.From(document.Source, span), target is not null, reason, document.Project));
                }
            }
        }
        // Use symbol binding for explicit/implicit interfaces and overrides. This avoids textual-name matching.
        foreach (var declaration in indexedDeclarations)
        {
            IEnumerable<ISymbol> contracts = [];
            if (declaration.Symbol is INamedTypeSymbol type)
                contracts = type.AllInterfaces;
            else if (declaration.Symbol.ContainingType is { } containing)
            {
                var interfaces = containing.AllInterfaces.SelectMany(i => i.GetMembers())
                    .Where(member => SymbolEqualityComparer.Default.Equals(containing.FindImplementationForInterfaceMember(member), declaration.Symbol));
                ISymbol? overridden = declaration.Symbol switch
                {
                    IMethodSymbol method => method.OverriddenMethod,
                    IPropertySymbol property => property.OverriddenProperty,
                    _ => null
                };
                contracts = overridden is null ? interfaces : interfaces.Append(overridden);
            }
            foreach (var contract in contracts)
            {
                var span = declaration.Node.Span;
                if (declaration.Source.StartsWith('\uFEFF')) span = new Microsoft.CodeAnalysis.Text.TextSpan(span.Start + 1, span.Length);
                response.Relationships.Add(new Edge("implementation", declaration.Id, TargetId(contract, declaration.Project),
                    contract.ToDisplayString(SymbolDisplayFormat.CSharpErrorMessageFormat), declaration.Path,
                    ByteRange.From(declaration.Source, span), true, null, declaration.Project));
            }
        }
        // An inherited base member may implement an interface introduced by a derived class.
        foreach (var declaration in indexedDeclarations.Where(d => d.Symbol is INamedTypeSymbol))
        {
            var type = (INamedTypeSymbol)declaration.Symbol;
            foreach (var contract in type.AllInterfaces.SelectMany(i => i.GetMembers()))
            {
                var implementation = type.FindImplementationForInterfaceMember(contract);
                if (implementation is null || !declarationMap.TryGetValue(BindingKey(implementation), out var sources)) continue;
                foreach (var source in sources)
                {
                    var targetId = TargetId(contract, declaration.Project);
                    if (response.Relationships.Any(e => e.Kind == "implementation" && e.SourceId == source.Id && e.TargetId == targetId)) continue;
                    var span = source.Node.Span;
                    if (source.Source.StartsWith('\uFEFF')) span = new Microsoft.CodeAnalysis.Text.TextSpan(span.Start + 1, span.Length);
                    response.Relationships.Add(new Edge("implementation", source.Id, targetId,
                        contract.ToDisplayString(SymbolDisplayFormat.CSharpErrorMessageFormat), source.Path,
                        ByteRange.From(source.Source, span), true, targetId is null ? "Resolved external or unindexed contract" : null,
                        declaration.Project));
                }
            }
        }
        response.Diagnostics.AddRange(workspaceDiagnostics);
        // Unanalyzed standalone files and failed projects must not imply full repository coverage.
        var analyzedPaths = documents.Select(d => d.Path).ToHashSet(StringComparer.Ordinal);
        foreach (var path in requested.Keys.Where(p => !analyzedPaths.Contains(p)))
            response.Diagnostics.Add(new AnalysisDiagnostic(path, null, "warning", "File not in a loaded project/configuration; syntax-only coverage", "roslyn"));
        response.Status = response.Projects.Count > 0 && response.Projects.All(p => p.Complete)
            && !response.Diagnostics.Any(d => d.Severity == "error" || d.Severity == "warning")
            && !response.Relationships.Any(e => !e.Resolved) ? "complete" : "incomplete";
        return response;
    }

    private static IEnumerable<string> FindProjects(string root)
    {
        foreach (var file in Directory.EnumerateFiles(root, "*.csproj")) yield return file;
        foreach (var directory in Directory.EnumerateDirectories(root))
        {
            var name = Path.GetFileName(directory);
            if (name.StartsWith('.') || name is "bin" or "obj" or "vendor" or "node_modules" or "packages") continue;
            if ((File.GetAttributes(directory) & FileAttributes.ReparsePoint) != 0) continue;
            foreach (var file in FindProjects(directory)) yield return file;
        }
    }
    private static bool IsInside(string root, string path) => Path.GetFullPath(path).StartsWith(root.TrimEnd(Path.DirectorySeparatorChar) + Path.DirectorySeparatorChar, StringComparison.Ordinal);
    private static string Relative(string root, string path) => Path.GetRelativePath(root, path).Replace('\\', '/');
    private static bool IsDeclaration(SyntaxNode node) => node is BaseTypeDeclarationSyntax or BaseMethodDeclarationSyntax
        or PropertyDeclarationSyntax or IndexerDeclarationSyntax or DelegateDeclarationSyntax;
    private static bool MatchesKind(string kind, SyntaxNode node) => kind switch
    {
        "method" => node is MethodDeclarationSyntax,
        "constructor" => node is ConstructorDeclarationSyntax,
        "property" => node is PropertyDeclarationSyntax,
        "indexer" => node is IndexerDeclarationSyntax,
        "operator" => node is OperatorDeclarationSyntax or ConversionOperatorDeclarationSyntax,
        _ => node is BaseTypeDeclarationSyntax or DelegateDeclarationSyntax
    };
    private static string SemanticId(ISymbol symbol)
    {
        if (symbol is IMethodSymbol method) symbol = (method.ReducedFrom ?? method).OriginalDefinition;
        else symbol = symbol.OriginalDefinition;
        return symbol.GetDocumentationCommentId() ?? symbol.ToDisplayString(SymbolDisplayFormat.FullyQualifiedFormat);
    }
    private static string BindingKey(ISymbol symbol) => $"{symbol.ContainingAssembly?.Identity}\0{SemanticId(symbol)}";
    private static string? FrameworkFromSymbols(string[] symbols)
    {
        foreach (var symbol in symbols)
        {
            var match = System.Text.RegularExpressions.Regex.Match(symbol, @"\A(NETSTANDARD|NETCOREAPP|NET)([0-9]+)(?:_([0-9]+))?\z");
            if (!match.Success) continue;
            var prefix = match.Groups[1].Value.ToLowerInvariant();
            var major = match.Groups[2].Value;
            return match.Groups[3].Success ? $"{prefix}{major}.{match.Groups[3].Value}" : $"{prefix}{major}";
        }
        return null;
    }
    private static string? ReadFramework(string? project)
    {
        if (project is null) return null;
        try
        {
            var xml = System.Xml.Linq.XDocument.Load(project);
            return xml.Descendants().FirstOrDefault(e => e.Name.LocalName == "TargetFramework")?.Value
                ?? xml.Descendants().FirstOrDefault(e => e.Name.LocalName == "TargetFrameworks")?.Value.Split(';').FirstOrDefault();
        }
        catch (System.Xml.XmlException) { return null; }
    }
}
