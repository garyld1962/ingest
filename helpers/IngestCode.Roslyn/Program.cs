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

/// <summary>
/// Entry point of the Roslyn Semantic Helper: reads one Helper Protocol request from stdin and
/// writes one response to stdout.
/// </summary>
/// <remarks>
/// The helper runs as its own process so that syntax indexing in the Rust binary never needs the
/// .NET SDK or MSBuild; a missing, failing or slow helper only reduces semantic coverage.
/// See docs/decisions/ingest-code-typescript-m1/0003-out-of-process-helper-protocol.md.
/// Serves FR-9 and FR-2.
/// </remarks>
public static class Program
{
    /// <summary>
    /// The JSON settings shared by request parsing and response writing: snake_case property names,
    /// matched case-sensitively.
    /// </summary>
    /// <remarks>
    /// [inferred] Case-sensitive matching keeps a field whose name differs only in case from
    /// binding to a property. Such a field is ignored and its property keeps the default value;
    /// the serializer does not reject it. The tests reuse these options so they parse exactly
    /// what the Rust side receives.
    /// </remarks>
    public static readonly JsonSerializerOptions JsonOptions = new()
    {
        PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower,
        PropertyNameCaseInsensitive = false
    };

    /// <summary>
    /// Registers MSBuild, analyzes the request read from stdin and writes the
    /// <see cref="Analysis"/> to stdout.
    /// </summary>
    /// <remarks>
    /// An exception from reading the request or from analysis, including an unreadable request or an
    /// unsupported protocol version, becomes an <c>unavailable</c> response carrying the exception
    /// message as an error diagnostic, and the process exits 0. MSBuild registration and response
    /// writing run outside that handler: if no .NET SDK or MSBuild instance can be registered, or
    /// stdout cannot be written, the exception is unhandled and the process ends with a non-zero
    /// exit. The Rust caller reports a non-zero exit as <c>unavailable</c>, so syntax lookup keeps
    /// working either way. See
    /// docs/decisions/ingest-code-typescript-m1/0003-out-of-process-helper-protocol.md. Serves FR-9.
    /// </remarks>
    /// <returns>
    /// 0 whenever a response was written, including an <c>unavailable</c> one; the method does not
    /// return when MSBuild registration or response writing throws.
    /// </returns>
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

/// <summary>One Helper Protocol request: which repository, project and build settings to analyze.</summary>
/// <remarks>
/// The request names the files and syntax Symbols that the Rust indexer already holds, so the helper
/// attaches semantic facts to existing Symbol ids instead of inventing its own identities. See
/// docs/decisions/ingest-code-typescript-m1/0003-out-of-process-helper-protocol.md. Serves FR-9.
/// </remarks>
/// <param name="ProtocolVersion">The Helper Protocol version; only 1 is accepted.</param>
/// <param name="Root">The repository root; every analyzed path must lie inside it.</param>
/// <param name="Project">A selected project or solution relative to <paramref name="Root"/>, or null to discover every <c>.csproj</c>.</param>
/// <param name="Configuration">The MSBuild configuration to load, such as <c>Debug</c>.</param>
/// <param name="TargetFramework">The one framework to load for a multi-target project, or null for the project default.</param>
/// <param name="Files">The indexed C# Source Files, with their content hashes and syntax Symbols.</param>
public sealed record Request(int ProtocolVersion, string Root, string? Project, string Configuration,
    string? TargetFramework, List<FileRequest> Files);

/// <summary>One Source File from the syntax index, with the hash it was indexed at.</summary>
/// <remarks>
/// The hash lets the helper refuse to report facts about bytes that changed after the syntax index
/// read them. Serves FR-9.
/// </remarks>
/// <param name="Path">The repository-relative path with forward slashes.</param>
/// <param name="ContentHash">The lowercase hex SHA-256 of the file's bytes.</param>
/// <param name="Symbols">The syntax Symbols declared in the file.</param>
public sealed record FileRequest(string Path, string ContentHash, List<SyntaxSymbol> Symbols);

/// <summary>A syntax Symbol the helper may bind to a Roslyn declaration.</summary>
/// <remarks>
/// Binding matches on the declaration's start byte and then its kind, because those are the facts
/// the syntax extractor and Roslyn both know exactly. Serves FR-9.
/// </remarks>
/// <param name="Id">The Symbol id assigned by the syntax index; the helper echoes it unchanged.</param>
/// <param name="Kind">The syntax kind, such as <c>method</c>, <c>constructor</c> or <c>class</c>.</param>
/// <param name="DeclarationRange">The declaration's Source Range in UTF-8 bytes.</param>
public sealed record SyntaxSymbol(string Id, string Kind, ByteRange DeclarationRange);

/// <summary>
/// A Source Range in UTF-8 bytes: exclusive end byte, 1-based lines and 0-based byte columns.
/// </summary>
/// <remarks>
/// Roslyn spans count UTF-16 code units, but the Code Index slices raw file bytes, so every range
/// the helper reports is converted to UTF-8 byte offsets before it leaves the process. A range
/// that disagrees with the syntax index by even one byte would attach a relationship to the wrong
/// text. Serves FR-9.
/// </remarks>
/// <param name="StartByte">The UTF-8 byte offset of the first byte.</param>
/// <param name="EndByte">The UTF-8 byte offset just past the last byte.</param>
/// <param name="StartLine">The 1-based line of the first byte.</param>
/// <param name="EndLine">The 1-based line of the end position.</param>
/// <param name="StartColumn">The 0-based UTF-8 byte column of the first byte.</param>
/// <param name="EndColumn">The 0-based UTF-8 byte column of the end position.</param>
public sealed record ByteRange(int StartByte, int EndByte, int StartLine, int EndLine, int StartColumn, int EndColumn)
{
    /// <summary>Converts a UTF-16 span over <paramref name="source"/> to a UTF-8 <see cref="ByteRange"/>.</summary>
    /// <remarks>
    /// The byte offset is the UTF-8 length of the text before the span boundary, so multi-byte
    /// characters count as their encoded length. Lines count <c>\n</c> only, so a CRLF line's
    /// <c>\r</c> belongs to that line. The caller owns byte-order-mark handling: when
    /// <paramref name="source"/> keeps the U+FEFF character that Roslyn's text drops, the caller
    /// shifts the span one UTF-16 unit right, and the mark then counts as its 3 UTF-8 bytes.
    /// [inferred] Recounting from the start of the text for each point costs time linear in the
    /// offset; ranges are few enough per file that this stays simpler than a line table.
    /// </remarks>
    /// <param name="source">The text the span indexes, as UTF-16.</param>
    /// <param name="span">The UTF-16 span to convert.</param>
    /// <returns>The same range in UTF-8 bytes, lines and byte columns.</returns>
    public static ByteRange From(string source, Microsoft.CodeAnalysis.Text.TextSpan span)
    {
        /// <summary>Measures the UTF-8 byte offset, line and byte column of one UTF-16 offset.</summary>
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

/// <summary>A compiler, workspace or helper diagnostic, reported with the analysis instead of thrown.</summary>
/// <remarks>
/// Diagnostics explain why coverage is reduced; any error or warning keeps the Semantic Analysis
/// <c>incomplete</c>. A compiler diagnostic's range is measured over Roslyn's text, which omits a
/// byte-order mark, so in a file that starts with one its bytes sit 3 earlier than the file's own.
/// Serves FR-9.
/// </remarks>
/// <param name="Path">The repository-relative file or project the diagnostic concerns, or null for the whole run.</param>
/// <param name="Range">The diagnostic's location, or null when it has no source location.</param>
/// <param name="Severity"><c>error</c> or <c>warning</c>.</param>
/// <param name="Message">The human-readable message, prefixed with the compiler id for compiler errors.</param>
/// <param name="Origin"><c>roslyn</c> for compiler and helper checks, <c>msbuild</c> for project loading.</param>
public sealed record AnalysisDiagnostic(string? Path, ByteRange? Range, string Severity, string Message, string Origin);

/// <summary>A semantic Relationship: a call, reference or implementation found by binding.</summary>
/// <remarks>
/// <paramref name="Resolved"/> means the compiler bound the site to one static symbol. It does not
/// require that symbol to be indexed: a call to a framework or package method is fully understood,
/// and such an edge carries a target name, no <paramref name="TargetId"/> and the reason
/// "Resolved external or unindexed target". [inferred] Counting these as unresolved would keep every
/// project that calls the base class library <c>incomplete</c> forever and hide the real binding
/// failures among them. Serves FR-9.
/// </remarks>
/// <param name="Kind"><c>call</c>, <c>reference</c> or <c>implementation</c>.</param>
/// <param name="SourceId">The Symbol id of the innermost indexed declaration containing the site, or null at file scope.</param>
/// <param name="TargetId">The indexed Symbol id of the target, or null when the target is unbound, external or unindexed.</param>
/// <param name="TargetName">The target's display name, or the site's source text when nothing bound.</param>
/// <param name="Path">The repository-relative file holding the site.</param>
/// <param name="Range">The site's Source Range in the file's own bytes.</param>
/// <param name="Resolved">True when binding selected a static target symbol.</param>
/// <param name="Reason">Why the edge is not a plain indexed static target, or null when it is.</param>
/// <param name="Project">The repository-relative project that analyzed the site.</param>
public sealed record Edge(string Kind, string? SourceId, string? TargetId, string TargetName,
    string Path, ByteRange Range, bool Resolved, string? Reason, string? Project);

/// <summary>A range with invocation syntax that is not a runtime call, such as <c>nameof(M)</c>.</summary>
/// <remarks>
/// The syntax index records every invocation as a candidate call; these ranges let the Rust side drop
/// the candidates that binding proved are not calls. Serves FR-9.
/// </remarks>
/// <param name="Path">The repository-relative file.</param>
/// <param name="Range">The invocation's Source Range in the file's own bytes.</param>
public sealed record NonCallRange(string Path, ByteRange Range);

/// <summary>Semantic facts for one syntax Symbol that binding matched to a Roslyn declaration.</summary>
/// <remarks>
/// <paramref name="SemanticId"/> is the compiler's documentation-comment id, so partial declarations
/// and overloads keep the identity Roslyn gives them. Serves FR-9.
/// </remarks>
/// <param name="SymbolId">The syntax Symbol id from the request.</param>
/// <param name="SemanticId">The Roslyn documentation-comment id of the original definition.</param>
/// <param name="Project">The repository-relative project that declared the symbol.</param>
/// <param name="Signature">The symbol's display signature in compiler error-message format.</param>
public sealed record Declaration(string SymbolId, string SemanticId, string Project, string Signature);

/// <summary>One loaded C# Project and the build settings its facts describe.</summary>
/// <remarks>
/// A Project is complete only when its compilation reports no compiler errors. A missing package,
/// a failed reference or an inactive build setting surfaces as compiler errors, and any binding
/// made after one may be wrong or missing, so such a Project cannot claim full coverage. Serves FR-9.
/// </remarks>
/// <param name="Path">The repository-relative project file.</param>
/// <param name="Name">The MSBuild project name.</param>
/// <param name="TargetFramework">The selected or detected target framework, or null when none could be read.</param>
/// <param name="Configuration">The MSBuild configuration loaded.</param>
/// <param name="ConditionalSymbols">The preprocessor symbols defined for this build; other branches were not analyzed.</param>
/// <param name="Complete">True when the compilation has no compiler errors.</param>
public sealed record ProjectInfo(string Path, string Name, string? TargetFramework, string Configuration,
    string[] ConditionalSymbols, bool Complete);

/// <summary>The Helper Protocol response: status, helper version and every semantic fact found.</summary>
/// <remarks>
/// Status starts at <c>incomplete</c> so a response is only <c>complete</c> after
/// <see cref="Analyzer.AnalyzeAsync"/> proves full coverage. See
/// docs/decisions/ingest-code-typescript-m1/0003-out-of-process-helper-protocol.md. Serves FR-9.
/// </remarks>
public sealed class Analysis
{
    /// <summary>The Helper Protocol version of this response; the Rust side rejects any other value.</summary>
    public int ProtocolVersion { get; init; } = 1;

    /// <summary><c>complete</c>, <c>incomplete</c> or <c>unavailable</c>.</summary>
    public string Status { get; set; } = "incomplete";

    /// <summary>
    /// The helper's version, part of the helper fingerprint; changing it invalidates cached semantic
    /// results.
    /// </summary>
    /// <remarks>[inferred] The suffix tracks the Roslyn package version the helper is built against.</remarks>
    public string HelperVersion { get; init; } = "roslyn-helper-v2/5.0.0";

    /// <summary>Every C# Project loaded, with its build settings and completeness.</summary>
    public List<ProjectInfo> Projects { get; set; } = [];

    /// <summary>The syntax Symbols that binding matched to Roslyn declarations.</summary>
    public List<Declaration> Declarations { get; set; } = [];

    /// <summary>Call, reference and implementation Relationships.</summary>
    public List<Edge> Relationships { get; set; } = [];

    /// <summary>Invocation-shaped ranges that are not runtime calls.</summary>
    public List<NonCallRange> NonCallRanges { get; set; } = [];

    /// <summary>Compiler, workspace and helper diagnostics that explain reduced coverage.</summary>
    public List<AnalysisDiagnostic> Diagnostics { get; set; } = [];
}

/// <summary>Loads C# projects with MSBuildWorkspace and turns Roslyn binding into Helper Protocol facts.</summary>
/// <remarks>
/// Uses Roslyn semantic models for references, calls and interface or override implementations,
/// rather than matching names in text, so overloads and same-named members stay distinct. See
/// docs/decisions/ingest-code-typescript-m1/0003-out-of-process-helper-protocol.md. Serves FR-9.
/// </remarks>
public static class Analyzer
{
    /// <summary>A syntax Symbol bound to its Roslyn symbol and declaration node.</summary>
    /// <remarks>
    /// [inferred] Keeps the source text so later passes can compute byte ranges without rereading
    /// the file. Serves FR-9.
    /// </remarks>
    /// <param name="Symbol">The declared Roslyn symbol.</param>
    /// <param name="Node">The declaration syntax node.</param>
    /// <param name="Id">The syntax Symbol id.</param>
    /// <param name="Path">The repository-relative file.</param>
    /// <param name="Source">The file's text decoded from its bytes, including any byte-order mark.</param>
    /// <param name="Project">The repository-relative project.</param>
    private sealed record IndexedDeclaration(ISymbol Symbol, SyntaxNode Node, string Id, string Path,
        string Source, string Project);

    /// <summary>A requested Source File that was loaded, hash-checked and bound.</summary>
    /// <remarks>
    /// [inferred] Every file is bound before any Relationship is resolved, so the syntax root and
    /// semantic model are kept here for the second pass over call and reference sites. Serves FR-9.
    /// </remarks>
    /// <param name="Document">The Roslyn document.</param>
    /// <param name="Root">The document's syntax root.</param>
    /// <param name="Model">The document's semantic model.</param>
    /// <param name="Path">The repository-relative file.</param>
    /// <param name="Source">The file's text decoded from its bytes, including any byte-order mark.</param>
    /// <param name="Project">The repository-relative project.</param>
    /// <param name="Declarations">The declarations in this file that matched a syntax Symbol.</param>
    private sealed record IndexedDocument(Document Document, SyntaxNode Root, SemanticModel Model,
        string Path, string Source, string Project, List<IndexedDeclaration> Declarations);

    /// <summary>Analyzes the requested files and returns their semantic facts and status.</summary>
    /// <remarks>
    /// <para>
    /// Byte-order mark: Roslyn drops a UTF-8 byte-order mark when it loads <c>SourceText</c>, so its
    /// spans start 3 bytes before the file's own bytes. Declarations are matched by measuring the
    /// span over Roslyn's text and adding 3 bytes. Relationship and Non-Call ranges are measured over
    /// the source decoded from the file bytes, which keeps U+FEFF as one character, so their spans
    /// shift one UTF-16 unit right. Both ways give offsets into the file exactly as stored.
    /// </para>
    /// <para>
    /// The file is read and hashed again before binding; a hash that differs from the request means
    /// the file changed after syntax indexing, and its facts are dropped with an error diagnostic.
    /// </para>
    /// <para>
    /// Status is <c>complete</c> only when at least one Project loaded, every Project is complete,
    /// no error or warning diagnostic was raised (including project-load failures and requested files
    /// outside any loaded Project), and every Relationship is resolved. Anything less is
    /// <c>incomplete</c>, so the Rust side retries semantic indexing on later runs. See
    /// docs/decisions/ingest-code-typescript-m1/0003-out-of-process-helper-protocol.md. Serves FR-9.
    /// </para>
    /// </remarks>
    /// <param name="request">The Helper Protocol request.</param>
    /// <returns>The analysis, with status <c>complete</c> or <c>incomplete</c>.</returns>
    /// <exception cref="InvalidDataException">The protocol version is not 1.</exception>
    /// <exception cref="DirectoryNotFoundException">The repository root does not exist.</exception>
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
        /// <summary>Returns the indexed Symbol id for a bound symbol, preferring a declaration in the same project.</summary>
        /// <remarks>
        /// [inferred] A shared source file compiled into several projects yields one declaration per
        /// project; preferring the caller's project keeps the edge inside the build that bound it.
        /// Returns null for an external or unindexed symbol.
        /// </remarks>
        string? TargetId(ISymbol symbol, string project) => declarationMap.TryGetValue(BindingKey(symbol), out var declarations)
            ? (declarations.FirstOrDefault(d => d.Project == project) ?? declarations[0]).Id : null;
        foreach (var document in documents)
        {
            /// <summary>Returns the Symbol id of the smallest indexed declaration enclosing a node, or null at file scope.</summary>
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

    /// <summary>Finds every <c>.csproj</c> under <paramref name="root"/> when the request names no project.</summary>
    /// <remarks>
    /// [inferred] Skips hidden, build-output, vendor and package directories and does not follow
    /// symbolic links or junctions, so discovery cannot leave the repository or load generated or
    /// third-party projects.
    /// </remarks>
    /// <param name="root">The directory to search.</param>
    /// <returns>Absolute project paths, lazily, in directory enumeration order.</returns>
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

    /// <summary>Returns true when <paramref name="path"/> lies strictly inside <paramref name="root"/>.</summary>
    /// <remarks>
    /// [inferred] Compares against the root plus a trailing separator, so a sibling such as
    /// <c>/repo-other</c> does not count as inside <c>/repo</c>; the comparison is ordinal.
    /// </remarks>
    /// <param name="root">The absolute repository root.</param>
    /// <param name="path">The path to test; it is made absolute first.</param>
    /// <returns>True when the path is inside the root.</returns>
    private static bool IsInside(string root, string path) => Path.GetFullPath(path).StartsWith(root.TrimEnd(Path.DirectorySeparatorChar) + Path.DirectorySeparatorChar, StringComparison.Ordinal);

    /// <summary>Returns <paramref name="path"/> relative to <paramref name="root"/> with forward slashes.</summary>
    /// <remarks>[inferred] Forward slashes make paths match the Rust index on every platform.</remarks>
    /// <param name="root">The absolute repository root.</param>
    /// <param name="path">The path to express relative to the root.</param>
    /// <returns>The repository-relative path.</returns>
    private static string Relative(string root, string path) => Path.GetRelativePath(root, path).Replace('\\', '/');

    /// <summary>Returns true for the declaration nodes that can carry a syntax Symbol.</summary>
    /// <param name="node">The syntax node to test.</param>
    /// <returns>True for type, method, property, indexer and delegate declarations.</returns>
    private static bool IsDeclaration(SyntaxNode node) => node is BaseTypeDeclarationSyntax or BaseMethodDeclarationSyntax
        or PropertyDeclarationSyntax or IndexerDeclarationSyntax or DelegateDeclarationSyntax;

    /// <summary>Returns true when a syntax Symbol's kind agrees with a Roslyn declaration node.</summary>
    /// <remarks>
    /// [inferred] More than one syntax Symbol can share a start byte; checking the kind keeps a
    /// Symbol from binding to a node of another kind.
    /// Unknown kinds are treated as type-like declarations.
    /// </remarks>
    /// <param name="kind">The syntax Symbol kind.</param>
    /// <param name="node">The Roslyn declaration node.</param>
    /// <returns>True when the kind and node agree.</returns>
    private static bool MatchesKind(string kind, SyntaxNode node) => kind switch
    {
        "method" => node is MethodDeclarationSyntax,
        "constructor" => node is ConstructorDeclarationSyntax,
        "property" => node is PropertyDeclarationSyntax,
        "indexer" => node is IndexerDeclarationSyntax,
        "operator" => node is OperatorDeclarationSyntax or ConversionOperatorDeclarationSyntax,
        _ => node is BaseTypeDeclarationSyntax or DelegateDeclarationSyntax
    };

    /// <summary>Returns a stable id for a symbol's original definition.</summary>
    /// <remarks>
    /// Uses the original definition, and for a reduced extension method the unreduced one, so a
    /// generic instantiation or extension call maps to the declaration it came from. Falls back to the
    /// fully qualified name when Roslyn has no documentation-comment id. [inferred] The
    /// documentation-comment id is chosen because it encodes overload parameter types and is stable
    /// across compilations.
    /// </remarks>
    /// <param name="symbol">The symbol to identify.</param>
    /// <returns>The documentation-comment id or fully qualified name.</returns>
    private static string SemanticId(ISymbol symbol)
    {
        if (symbol is IMethodSymbol method) symbol = (method.ReducedFrom ?? method).OriginalDefinition;
        else symbol = symbol.OriginalDefinition;
        return symbol.GetDocumentationCommentId() ?? symbol.ToDisplayString(SymbolDisplayFormat.FullyQualifiedFormat);
    }

    /// <summary>Returns the key that joins a bound symbol to the indexed declarations of the same symbol.</summary>
    /// <remarks>
    /// [inferred] Prefixes the containing assembly identity so two projects that declare the same
    /// fully qualified member stay distinct; the NUL separator cannot occur in either part.
    /// </remarks>
    /// <param name="symbol">The symbol to key.</param>
    /// <returns>The assembly identity and semantic id, separated by NUL.</returns>
    private static string BindingKey(ISymbol symbol) => $"{symbol.ContainingAssembly?.Identity}\0{SemanticId(symbol)}";

    /// <summary>Recovers a target framework moniker from MSBuild's generated preprocessor symbols.</summary>
    /// <remarks>
    /// MSBuild defines symbols such as <c>NET10_0</c> for the framework actually loaded, which is more
    /// reliable than the project file for multi-target projects. Maps <c>NET10_0</c> to
    /// <c>net10.0</c>. The anchored pattern skips the version-range symbols such as
    /// <c>NET10_0_OR_GREATER</c>.
    /// </remarks>
    /// <param name="symbols">The project's preprocessor symbols.</param>
    /// <returns>The framework moniker, or null when no symbol names one.</returns>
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

    /// <summary>Reads the target framework from a project file as a last resort.</summary>
    /// <remarks>
    /// Uses <c>TargetFramework</c>, or else the first entry of <c>TargetFrameworks</c>. A project file
    /// that is not valid XML yields null rather than failing the analysis, because the framework is
    /// descriptive metadata. [inferred] Properties set by imports or conditions are not evaluated.
    /// </remarks>
    /// <param name="project">The project file path, or null.</param>
    /// <returns>The framework moniker, or null when none could be read.</returns>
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
