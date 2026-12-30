using System.Text;
using System.Text.Encodings.Web;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace QwenLocalChat.Core;

public sealed partial class CreativeDialogueIndex
{
    private static readonly JsonSerializerOptions CopyFormat = new() { Encoder = JavaScriptEncoder.UnsafeRelaxedJsonEscaping };
    private static JsonObject ObjectAt(string path) => JsonNode.Parse(File.ReadAllText(path))!.AsObject();
    private static string DataHash(byte[] data) => Convert.ToHexStringLower(System.Security.Cryptography.SHA256.HashData(data));

    private static void RequireLocal(string directory)
    {
        for (var folder = new DirectoryInfo(directory); folder != null; folder = folder.Parent)
            if ((folder.Attributes & FileAttributes.ReparsePoint) != 0)
                throw new InvalidOperationException("路径中有链接，请从独立的原作与中文副本复核。");
    }

    private void CheckRoots()
    {
        RequireLocal(_copyData);
        RequireLocal(_sourceData);
        RequireLocal(_work);
        var record = Path.Combine(_copy,"来源.txt");
        if (!File.Exists(record) || !Same(Dir(File.ReadAllText(record).Trim(),"副本来源"),_source) ||
            Same(_source,_copy) || _source.StartsWith(_copy+Path.DirectorySeparatorChar,StringComparison.OrdinalIgnoreCase) ||
            _copy.StartsWith(_source+Path.DirectorySeparatorChar,StringComparison.OrdinalIgnoreCase))
            throw new InvalidOperationException("原作与中文副本必须相互独立，来源记录必须一致。");
        foreach (var name in new[]{"剧情修复写入中.json","旧版沿用写入中.json","创作改译写入中.json"})
            if (File.Exists(Path.Combine(_work,name))) throw new InvalidOperationException("有未完成的写入，请核对该任务的复核记录和备份。");
    }

    private static Dictionary<string,string> MapHashes(string data)
    {
        var files = new Dictionary<string,string>(StringComparer.OrdinalIgnoreCase);
        foreach (var path in Directory.EnumerateFiles(data,"*.json"))
        {
            if ((File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0) throw LostLocation();
            files.Add(Path.GetFileName(path),Hash(path).ToLowerInvariant());
        }
        return files;
    }

    private static bool SameFiles(Dictionary<string,string> expected,Dictionary<string,string> actual)
        => expected.Count == actual.Count && expected.All(p => actual.GetValueOrDefault(p.Key) == p.Value);

    private static void StageData(string data,string destination,Dictionary<string,string> expected)
    {
        Directory.CreateDirectory(destination);
        foreach (var name in expected.Keys)
            File.Copy(Path.Combine(data,name),Path.Combine(destination,name));
        if (!SameFiles(expected,MapHashes(destination))) throw LostLocation();
    }

    // The pack saves its decision *before* rebuilding the entire game, including pending edits.
    // Let that operation run only on disposable copies. Only the chosen 401 rows and their
    // matching review entry are taken from the result. Other pending decisions remain pending.
    public async Task CommitAsync(CreativeDialoguePreview preview, CreativeDialogueUndoToken? undo,
        CreativeDialogueToolSettings tools, Action<CreativeDialogueUndoToken?> saveReceipt, CancellationToken cancel)
    {
        CheckRoots();
        var token = preview.Token;
        var launch = undo == null ? BuildApply(preview,tools) : BuildUndo(undo,tools);
        var row = Row(token);
        var sourceHashes = MapHashes(_sourceData);
        var destHashes = MapHashes(_copyData);
        var actualMap = Path.Combine(_copyData,token.File);
        var before = File.Exists(_reviewPath) ? ObjectAt(_reviewPath) : null;
        if (before != null && (!Same(before["source"]?.ToString() ?? "",_source) || !Same(before["dest"]?.ToString() ?? "",_copy) ||
            before["dest_hashes"] is not JsonObject baseline || !SameFiles(destHashes,baseline.ToDictionary(p=>p.Key,p=>p.Value!.ToString()))))
            throw new InvalidOperationException("中文副本在复核工具外有改动，未写入决定。请先合并手改。");
        var stage = Directory.CreateTempSubdirectory("local-ai-dialogue-");
        try
        {
            var source = Path.Combine(stage.FullName,"source");
            var dest = Path.Combine(stage.FullName,"copy");
            var work = stage.CreateSubdirectory("work").FullName;
            var data = Path.Combine(dest,"data");
            StageData(_sourceData,Path.Combine(source,"data"),sourceHashes);
            StageData(_copyData,data,destHashes);
            File.WriteAllText(Path.Combine(work,"source.txt"),source);
            File.WriteAllText(Path.Combine(dest,"来源.txt"),source);
            File.Copy(_locationsPath,Path.Combine(work,"locations.json"));
            File.Copy(_translationsPath,Path.Combine(work,"ManualTransFile.json"));
            var reviewFile = Path.Combine(work,"正文复核.json");
            if (before != null)
            {
                var staged = before.DeepClone();
                staged["source"] = source;
                staged["dest"] = dest;
                File.WriteAllText(reviewFile,staged.ToJsonString(CopyFormat));
            }
            var args = launch.Arguments.ToArray();
            if (args[2] != "--review" || args[4] != "--work") throw LostLocation();
            args[3] = dest;
            args[5] = work;
            var isolated = launch with { Arguments = args, Environment = new Dictionary<string,string>(launch.Environment)
                { ["PYTHONDONTWRITEBYTECODE"] = "1" } };
            var code = await new HanhuaProcessHost().RunAsync(isolated,_ => {},_ => {},cancel).ConfigureAwait(false);
            if (code != 0) throw new InvalidOperationException("本机改译工具未通过隔离检查。中文副本与决定均未更改。");
            var expected = undo == null ? preview.Proposed : undo.Previous ?? preview.Before.Baseline;
            if (ReadAt(data,row,referenceData:_sourceData) != expected) throw LostLocation();
            var key = token.LocationOrdinal+"-"+CreativePiece.Digest(token.Source+"\0"+token.LocationOrdinal)[..16];
            var changed = ObjectAt(reviewFile);
            var decision = changed["overrides"]?[key];
            if (undo == null ? decision?["translation"]?.GetValue<string>() != expected : decision != null) throw LostLocation();
            var nextMap = PatchMessage(actualMap,Path.Combine(data,token.File),row);
            var nextReview = before ?? new JsonObject { ["version"]=1, ["source"]=_source, ["dest"]=_copy,
                ["kept"]=new JsonArray(), ["global_locks"]=new JsonArray(), ["global_previous"]=new JsonObject() };
            nextReview["overrides"] ??= new JsonObject();
            if (undo == null) nextReview["overrides"]![key] = decision!.DeepClone();
            else nextReview["overrides"]!.AsObject().Remove(key);
            var nextHashes = new Dictionary<string,string>(destHashes) { [token.File] = DataHash(nextMap) };
            nextReview["dest_hashes"] = JsonSerializer.SerializeToNode(nextHashes);
            byte[]? nextRecord = JsonSerializer.SerializeToUtf8Bytes(nextReview,CopyFormat);
            var backupParent = Directory.CreateDirectory(Path.Combine(_work,"正文复核备份")).FullName;
            RequireLocal(backupParent);
            if (undo is { Backup: { } saved } && Guid.TryParseExact(saved,"N",out _))
            {
                var prior = Path.Combine(backupParent,"创作-"+saved);
                RequireLocal(prior);
                var originalMap = Path.Combine(prior,token.File);
                var originalReview = Path.Combine(prior,"正文复核.json");
                var previous = undo.Token.Snapshot;
                if (Hash(originalMap) != previous.CopyHash ||
                    (File.Exists(originalReview) ? Hash(originalReview) : "") != previous.ReviewHash ||
                    !JsonNode.DeepEquals(ObjectAt(originalMap),JsonNode.Parse(nextMap))) throw LostLocation();
                nextMap = File.ReadAllBytes(originalMap);
                nextRecord = File.Exists(originalReview) ? File.ReadAllBytes(originalReview) : null;
            }
            cancel.ThrowIfCancellationRequested();
            CheckRoots();
            if (Snapshot(token.File) != preview.Before.Snapshot || !SameFiles(destHashes,MapHashes(_copyData)) ||
                !SameFiles(sourceHashes,MapHashes(_sourceData))) throw LostLocation();
            var id = Guid.NewGuid().ToString("N");
            var backup = Directory.CreateDirectory(Path.Combine(backupParent,"创作-"+id)).FullName;
            File.Copy(actualMap,Path.Combine(backup,token.File));
            if (File.Exists(_reviewPath)) File.Copy(_reviewPath,Path.Combine(backup,"正文复核.json"));
            var pending = Path.Combine(_work,"创作改译写入中.json");
            using (var marker = new FileStream(pending,FileMode.CreateNew,FileAccess.Write,FileShare.None))
                JsonSerializer.Serialize(marker,new { File=token.File,Backup=id,Before=preview.Before.Snapshot,After=DataHash(nextMap) });
            try
            {
                if (Snapshot(token.File) != preview.Before.Snapshot) throw LostLocation();
                ReplaceBytes(actualMap,nextMap);
                ReplaceBytes(_reviewPath,nextRecord);
                if (undo == null) saveReceipt(VerifyApplied(preview) with { Backup = id });
                else { VerifyUndone(undo); saveReceipt(null); }
            }
            catch
            {
                var oldReview = Path.Combine(backup,"正文复核.json");
                if (Hash(actualMap) == DataHash(nextMap).ToUpperInvariant())
                    ReplaceBytes(actualMap,File.ReadAllBytes(Path.Combine(backup,token.File)));
                if (nextRecord == null ? !File.Exists(_reviewPath) :
                    File.Exists(_reviewPath) && Hash(_reviewPath) == DataHash(nextRecord).ToUpperInvariant())
                    ReplaceBytes(_reviewPath,File.Exists(oldReview) ? File.ReadAllBytes(oldReview) : null);
                if (Snapshot(token.File) == preview.Before.Snapshot) File.Delete(pending);
                throw;
            }
            File.Delete(pending);
        }
        finally
        {
            try { stage.Delete(recursive:true); }
            catch (Exception e) when (e is IOException or UnauthorizedAccessException) { }
        }
    }

    private static void ReplaceBytes(string path,byte[]? bytes)
    {
        if (bytes == null) { File.Delete(path); return; }
        var tmp = path+"."+Guid.NewGuid().ToString("N")+".tmp";
        try
        {
            using (var output = new FileStream(tmp,FileMode.CreateNew,FileAccess.Write,FileShare.None))
            {
                output.Write(bytes);
                output.Flush(true);
            }
            File.Move(tmp,path,true);
        }
        finally { File.Delete(tmp); }
    }

    private byte[] PatchMessage(string current,string staged,JsonElement row)
    {
        var (owner,page,index) = Address(row);
        using var source = JsonDocument.Parse(File.ReadAllText(Path.Combine(_sourceData,Text(row,"file"))));
        var original = Commands(source.RootElement,owner,page);
        (JsonObject Map,JsonArray List,int Header) Locate(string path)
        {
            var map = ObjectAt(path);
            var list = map["events"]!.AsArray().Single(node=>node?["id"]?.GetValue<int>()==owner)!["pages"]![page]!["list"]!.AsArray();
            using var parsed = JsonDocument.Parse(list.ToJsonString());
            return (map,list,MatchCommand(original,parsed.RootElement,index));
        }
        var actual = Locate(current);
        var result = Locate(staged);
        int at = actual.Header+1;
        while (at < actual.List.Count && actual.List[at]!["code"]!.GetValue<int>() == 401)
            actual.List.RemoveAt(at);
        for (int i = result.Header+1; i < result.List.Count && result.List[i]!["code"]!.GetValue<int>() == 401; i++)
            actual.List.Insert(at++,result.List[i]!.DeepClone());
        return JsonSerializer.SerializeToUtf8Bytes(actual.Map,CopyFormat);
    }
}
