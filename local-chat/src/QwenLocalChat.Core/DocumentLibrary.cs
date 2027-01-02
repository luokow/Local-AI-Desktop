using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;

namespace QwenLocalChat.Core;

public enum LibraryStatus { Added, Unchanged, Updated, Missing, Unreadable }

public sealed record LibraryEdit(string Version, [property: JsonRequired] int Index,
    string Location, string Original, string Text, [property: JsonRequired] bool Ocr);

public sealed record LibraryItem(string Path, string Id, string Version, LibraryStatus Status,
    IReadOnlyList<DocumentPassage> Parts, IReadOnlyList<LibraryEdit> Edits)
{
    private bool Matches(LibraryEdit edit) => edit.Version == Version
        && Parts.ElementAtOrDefault(edit.Index) is { } part && part.Location == edit.Location
        && (edit.Ocr ? part.IsOcr : part.Text == edit.Original);

    public IEnumerable<LibraryEdit> Previous => Edits.Where(e => !e.Ocr && !Matches(e));
    private LibraryEdit? Correction(int index) => Edits.LastOrDefault(e => !e.Ocr && e.Index == index && Matches(e));

    public int? FirstSlideWithoutText()
    {
        if (Parts.FirstOrDefault()?.SlideCount is not int slides) return null;
        var pages = Parts.Select(p=>p.Page).ToHashSet();
        for (int n=1; n<=slides; n++)
            if (!pages.Contains(n)) return n;
        return null;
    }

    public DocumentPassage Current(int index)
    {
        var part = Parts[index];
        var edit = Correction(index);
        // Raw locations bind saved corrections. Only the displayed and attached copy follows a renamed chapter.
        if (part.HeadingIndex is int heading && Correction(heading) is { } title)
            part = part with { Location = OfficeDocumentText.ChapterLabel(title.Text) + part.Location[part.Location.LastIndexOf('¶')..] };
        return edit is null ? part : part with { Text=edit.Text };
    }
}

public sealed record LibraryHit(LibraryItem Item, int Index, DocumentPassage Passage);

public sealed record LibraryScan(string Source, bool Folder, IReadOnlyList<LibraryItem> Items, int Skipped)
{
    public IEnumerable<LibraryHit> Search(string query)
    {
        query = query.Trim();
        foreach (var file in Items)
        {
            var named = System.IO.Path.GetFileName(file.Path).Contains(query,StringComparison.OrdinalIgnoreCase);
            for (int i = 0; i < file.Parts.Count; i++)
            {
                var part = file.Current(i);
                if (named || part.Text.Contains(query,StringComparison.OrdinalIgnoreCase)
                    || part.Location.Contains(query,StringComparison.OrdinalIgnoreCase))
                    yield return new(file,i,part);
            }
        }
    }
}

/// <summary>Explicit local scans. Persist identities and edits, not the contents of a folder.</summary>
public sealed partial class DocumentLibrary
{
    private sealed record Entry(string Path, string Version)
    {
        [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingDefault)] public bool SourceExcluded { get; init; }
    }
    private sealed record Manifest(string Source, bool Folder, List<Entry> Files);
    private readonly string _directory;
    private readonly string _manifest;
    private static readonly object WriteLock = new();
    private const int MaxRecordSize = 8 * 1024 * 1024;

    public DocumentLibrary(string localChatRoot)
    {
        var root = LocalDocumentFiles.CheckPath(localChatRoot,true);
        _directory = DirectoryUnder(DirectoryUnder(root,"data"),"document-library");
        _manifest = Path.Combine(_directory,"last.json");
    }

    public string? LastSource => Load<Manifest>(_manifest)?.Source;

    private static string Id(string path) => LocalDocumentFiles.Hash(Encoding.UTF8.GetBytes(path));
    private string Edits(string id) => Path.Combine(_directory,id + ".json");
    private static string DirectoryUnder(string parent, string name)
    {
        LocalDocumentFiles.CheckPath(parent,true);
        var path = Path.Combine(parent,name);
        Directory.CreateDirectory(path);
        return LocalDocumentFiles.CheckPath(path,true);
    }

    private static T? Load<T>(string path) where T: class
    {
        try { return JsonSerializer.Deserialize<T>(LocalDocumentFiles.Read(path, MaxRecordSize)) ?? throw new InvalidDataException(); }
        catch (FileNotFoundException) { return null; }
    }

    private static void Save(string path, byte[] bytes, bool replace)
    {
        if (bytes.Length > MaxRecordSize) throw new InvalidDataException();
        LocalDocumentFiles.CheckPath(Path.GetDirectoryName(path)!,true);
        if (replace)
        {
            AtomicTextFile.Write(path, Encoding.UTF8.GetString(bytes));
            return;
        }
        var temp = path + "." + Guid.NewGuid().ToString("N") + ".tmp";
        using (var output = new FileStream(temp,FileMode.CreateNew,FileAccess.Write,FileShare.None))
        {
            output.Write(bytes);
            output.Flush(true);
        }
        try { File.Move(temp,path); }
        finally { File.Delete(temp); }
    }

    public LibraryScan Scan(string pickedPath, CancellationToken token = default, bool? expectedFolder = null)
    {
        token.ThrowIfCancellationRequested();
        if (!Path.IsPathFullyQualified(pickedPath)) throw new IOException();
        var source = Path.TrimEndingDirectorySeparator(Path.GetFullPath(pickedPath));
        var previous = Load<Manifest>(_manifest);
        string history = Path.Combine(_directory,"source-" + Id(source) + ".json");
        if (previous?.Source != source) previous = Load<Manifest>(history);
        if (previous != null && previous.Source != source) throw new InvalidDataException();
        bool folder;
        try
        {
            try { LocalDocumentFiles.CheckPath(source,true); folder = true; }
            catch (IOException) { LocalDocumentFiles.CheckPath(source); folder = false; }
        }
        catch (Exception e) when (previous != null && e is (FileNotFoundException or DirectoryNotFoundException))
        {
            folder = previous.Folder;
            return new(source,folder,previous.Files.Select(x => Missing(x)).ToArray(),0);
        }
        if ((expectedFolder ?? previous?.Folder) is { } expected && folder != expected) throw new InvalidDataException();
        if (folder && source == Path.GetPathRoot(source)) throw new InvalidDataException();
        var names = new List<string>();
        int skipped = 0, enumerated = 0;
        void Visit(string directory, int depth)
        {
            if (depth > 12) { skipped++; return; }
            foreach (var entry in new DirectoryInfo(LocalDocumentFiles.CheckPath(directory,true)).EnumerateFileSystemInfos())
            {
                token.ThrowIfCancellationRequested();
                if (++enumerated > 20000 || names.Count >= 256) throw new InvalidDataException();
                if ((entry.Attributes & (FileAttributes.ReparsePoint | FileAttributes.Device | FileAttributes.Offline |
                    FileAttributes.Hidden | FileAttributes.System)) != 0 || entry.Name.StartsWith('~')
                    || entry.Name.StartsWith('.') || string.Equals(entry.FullName,_directory,StringComparison.OrdinalIgnoreCase))
                { skipped++; continue; }
                if (entry is DirectoryInfo)
                {
                    try { Visit(entry.FullName,depth+1); }
                    catch (Exception e) when (e is IOException or UnauthorizedAccessException) { skipped++; }
                }
                else if (LocalDocumentReader.Supports(entry.Name)) names.Add(entry.FullName);
                else skipped++;
            }
        }

        // A restored set has an explicit allow-list. Never discover extra files in it.
        var restored = folder && IsRestoredFolder(source);
        if (restored)
        {
            if (previous == null || previous.Files.Count > 256) throw new InvalidDataException();
            foreach (var entry in previous.Files)
            {
                RequireRestoredPath(source,entry.Path);
                names.Add(entry.Path);
            }
        }
        else if (folder) Visit(source,0);
        else if (LocalDocumentReader.Supports(source) || LocalDocumentReader.IsScan(source)) names.Add(source);
        else throw new InvalidDataException();
        if (!restored) names.Sort(StringComparer.Ordinal);
        var known = previous?.Files.ToDictionary(e=>e.Path,StringComparer.Ordinal) ?? [];
        var items = new List<LibraryItem>();
        var records = new List<Entry>();
        long total = 0, read = 0;
        foreach (var path in names)
        {
            token.ThrowIfCancellationRequested();
            if (read > 128L*1024*1024) throw new InvalidDataException();
            var id = Id(path);
            known.Remove(path,out var old);
            var edits = Load<LibraryEdit[]>(Edits(id)) ?? [];
            if (restored && old is { SourceExcluded:true })
            {
                items.Add(new(path,id,old.Version,LibraryStatus.Missing,[],edits));
                records.Add(old);
                continue;
            }
            var version = old?.Version ?? "";
            IReadOnlyList<DocumentPassage> parts;
            try
            {
                var bytes = LocalDocumentReader.ReadSource(path);
                read += bytes.Length;
                version = LocalDocumentFiles.Hash(bytes);
                parts = LocalDocumentReader.Extract(path,bytes,token);
            }
            catch (Exception e) when (restored && old != null && e is FileNotFoundException or DirectoryNotFoundException)
            {
                items.Add(new(path,id,old.Version,LibraryStatus.Missing,[],edits));
                records.Add(old);
                continue;
            }
            catch (Exception e) when (e is not OperationCanceledException and not OutOfMemoryException)
            {
                items.Add(new(path,id,version,LibraryStatus.Unreadable,[],edits));
                records.Add(new(path,version));
                continue;
            }
            total += parts.Sum(p=>p.Location.Length+p.Text.Length+80L);
            if (total > 8_000_000 || read > 128L*1024*1024) throw new InvalidDataException();
            var status = old == null ? LibraryStatus.Added : old.Version == version ? LibraryStatus.Unchanged : LibraryStatus.Updated;
            items.Add(Apply(new(path,id,version,status,parts,edits)));
            records.Add(new(path,version));
        }
        LibraryItem Missing(Entry e) => new(e.Path,Id(e.Path),e.Version,LibraryStatus.Missing,[],Load<LibraryEdit[]>(Edits(Id(e.Path))) ?? []);
        foreach (var old in known.Values)
        {
            items.Add(Missing(old));
            records.Add(old);
        }
        token.ThrowIfCancellationRequested();
        lock (WriteLock)
        {
            token.ThrowIfCancellationRequested();
            var catalog = JsonSerializer.SerializeToUtf8Bytes(new Manifest(source,folder,records));
            Save(history,catalog,true);
            Save(_manifest,catalog,true);
        }
        return new(source,folder,items,skipped);
    }

    private static LibraryItem Apply(LibraryItem item)
    {
        var parts = item.Parts.ToArray();
        foreach (var edit in item.Edits)
            if (edit.Ocr && edit.Version == item.Version && parts.ElementAtOrDefault(edit.Index) is {Text.Length:0} page
                && page.Location == edit.Location)
                parts[edit.Index] = page with { Text = edit.Text, IsOcr=true };
        return item with { Parts = parts };
    }

    public static byte[] Verify(LibraryItem item)
    {
        var bytes = LocalDocumentReader.ReadSource(item.Path);
        if (LocalDocumentFiles.Hash(bytes) != item.Version) throw new IOException();
        return bytes;
    }

    private void VerifyEdits(LibraryItem item)
    {
        if (item.Id != Id(item.Path) || !(Load<LibraryEdit[]>(Edits(item.Id)) ?? []).SequenceEqual(item.Edits))
            throw new IOException();
    }

    public LibraryItem Edit(LibraryItem item, int index, string text, bool ocr=false)
    {
        if (string.IsNullOrWhiteSpace(text) || text.Contains('\0') || text.Length > ChatAttachmentPolicy.MaximumMaxCharsPerFile)
            throw new InvalidDataException();
        var part = item.Parts[index];
        if (ocr && (part.Text.Length != 0 || item.Current(index).Text.Length != 0)) throw new InvalidOperationException();
        lock (WriteLock)
        {
            Verify(item);
            VerifyEdits(item);
            var edits = item.Edits.Where(e => e.Version != item.Version || e.Index != index || e.Ocr != ocr
                || e.Location != part.Location || e.Original != part.Text).ToList();
            if (text != part.Text) edits.Add(new(item.Version,index,part.Location,part.Text,text,ocr));
            var path = Edits(item.Id);
            Save(path,JsonSerializer.SerializeToUtf8Bytes(edits),true);
            return Apply(item with { Edits=Load<LibraryEdit[]>(path)! });
        }
    }

    // Put only the selected text into the existing attachment pipeline. Never
    // give it a directory, editable source path, or callback for more context.
    public string Attach(LibraryItem item, int? index, ChatAttachmentPolicy policy, string? selection=null)
    {
        policy = policy.Normalized();
        if (!policy.AllowText || item.Parts.Count == 0) throw new InvalidOperationException();
        var sourceBytes = Verify(item);
        VerifyEdits(item);
        string text, where;
        if (index is int i)
        {
            var part = item.Current(i);
            if (selection != null && !part.Text.ReplaceLineEndings("\n").Contains(selection.ReplaceLineEndings("\n"),StringComparison.Ordinal))
                throw new InvalidDataException();
            text = selection ?? part.Text;
            // A chapter heading is document content. An excerpt must not
            // disclose the omitted heading through its attachment name.
            var anchor = part.Location.LastIndexOf('¶');
            where = anchor >= 0
                && Path.GetExtension(item.Path).Equals(".docx",StringComparison.OrdinalIgnoreCase)
                ? part.Location[anchor..] : part.Location;
        }
        else
        {
            var parts = Enumerable.Range(0,item.Parts.Count).Select(item.Current).ToArray();
            if (parts.Any(part=>part.ChunkOffset == null && string.IsNullOrWhiteSpace(part.Text))) throw new InvalidDataException();
            // Keep passage indices stable for saved edits, including those after a textless slide.
            if (item.FirstSlideWithoutText() != null) throw new InvalidDataException();
            if (parts[0].Offset != null)
            {
                var raw = ChatAttachmentComposer.DecodeText(sourceBytes);
                var output = new StringBuilder();
                int offset = 0;
                for (int row=0; row<item.Parts.Count; row++)
                {
                    int start = item.Parts[row].Offset!.Value;
                    output.Append(raw,offset,start-offset).Append(parts[row].Text);
                    offset = start + item.Parts[row].Text.Length;
                }
                output.Append(raw,offset,raw.Length-offset);
                text=output.ToString();
            }
            else
            {
                var output = new StringBuilder();
                foreach (var part in parts)
                {
                    if (part.ChunkOffset > 0) output.Append(part.Text);
                    else
                    {
                        if (output.Length > 0) output.Append('\n');
                        output.Append(part.Render());
                    }
                }
                text=output.ToString();
            }
            where = "ALL";
        }
        if (string.IsNullOrWhiteSpace(text) || text.Length > policy.MaxCharsPerFile || Encoding.UTF8.GetByteCount(text) > policy.MaxBytesPerFile)
            throw new InvalidDataException();
        var bytes = Encoding.UTF8.GetBytes(text);
        var version = LocalDocumentFiles.Hash(bytes);
        var dir = DirectoryUnder(DirectoryUnder(_directory,"selections"),version);
        var label = $"{AnswerSource.Excerpt(Path.GetFileName(item.Path),58)} · {where}";
        label = string.Concat(label.Select(c => Path.GetInvalidFileNameChars().Contains(c) || char.IsControl(c) ? '_' : c));
        var name = AnswerSource.Excerpt(label,110) + " · " + item.Id[..8] + ".txt";
        var path = Path.Combine(dir,name);
        lock (WriteLock)
        {
            if (!File.Exists(path)) Save(path,bytes,false);
            if (!LocalDocumentFiles.Read(path,policy.MaxBytesPerFile).SequenceEqual(bytes)) throw new IOException();
        }
        return path;
    }
}
