using System.Text;
using System.Text.Json;
using QwenLocalChat.Core;

internal static class WorkspaceApiTests
{
    private static void Check(bool matched)
    {
        if (!matched) throw new Exception("Unexpected workspace API state");
    }

    private static void Rejected(Action operation)
    {
        try { operation(); }
        catch (Exception error) when (error is InvalidOperationException or ArgumentException) { return; }
        throw new Exception("Expected an isolated workspace or route");
    }

    public static void Catalog()
    {
        var root = Path.Combine(Path.GetTempPath(), Guid.NewGuid().ToString("N"));
        var saved = new List<ChatApiProfile>();
        const string key = "fixture-credential-no-account";
        Directory.CreateDirectory(Path.Combine(root,"data"));
        try
        {
            foreach (var (area, protocol, suffix) in new[]
            {
                (WorkspaceKind.Chat, ChatApiProtocol.ChatCompletions, "/chat/completions"),
                (WorkspaceKind.Video, ChatApiProtocol.DashScopeVideo, "/services/aigc/video-generation/video-synthesis"),
                (WorkspaceKind.Image, ChatApiProtocol.OpenAIImages, "/images/generations"),
                (WorkspaceKind.Hanhua, ChatApiProtocol.QwenMt, "/chat/completions"),
            })
            {
                var store = new ChatApiStore(root, area);
                const string address = "https://example.invalid/route/v1";
                Check(store.LoadAll().Count == 0);
                Rejected(() => store.SaveModel(null, false, "", protocol, "http://example.invalid", "A", key, new()));
                Rejected(() => store.SaveModel(null, false, "", area == WorkspaceKind.Chat ?
                    ChatApiProtocol.OpenAIImages : ChatApiProtocol.ChatCompletions, address, "A", key, new()));
                var a = store.SaveModel(null, false, "Same", protocol, address, "A", key, new());
                Check(a.Endpoint.AbsoluteUri == address + suffix && !JsonSerializer.Serialize(store.Open(a)).Contains(key));
                var b = store.SaveModel(a, true, "Same", protocol, a.Endpoint.AbsoluteUri, "B", "", new());
                Check(store.LoadAll().Count == 2 && store.Open(a).Profile.Model == "A");
                Rejected(() => store.SaveModel(b, false, "Same", protocol, address+"/elsewhere","B","",new()));
                foreach (var other in saved) Rejected(() => store.Open(other));
                var next = store.SaveModel(b, false, "Same", protocol, address+"/v2","B",key,new());
                Rejected(() => store.Open(b));
                Rejected(() => store.Open(a));
                store.RemoveModel(next);
                var last = store.LoadAll().Single();
                Check(last.Model == "A");
                saved.Add(last);
                Check(Directory.EnumerateFiles(Path.Combine(root,"data"),"*.bin").All(f =>
                    !Encoding.UTF8.GetString(File.ReadAllBytes(f)).Contains(key)));
            }
            Check(new ChatApiStore(root).Open(saved[0]).Profile == saved[0]);
            var image = new ChatApiStore(root, WorkspaceKind.Image);
            image.RemoveService(saved[2]);
            Check(!image.LoadAll().Any());
            Rejected(() => image.Open(saved[2]));
            Check(new ChatApiStore(root, WorkspaceKind.Hanhua).Open(saved[3]).Profile.Model == "A");
            Check(new ChatApiStore(root, WorkspaceKind.Video).Open(saved[1]).Profile.Model == "A");
            Check(ChatApiProtocolInfo.ParseEndpoint("https://api.openai.com", ChatApiProtocol.OpenAIImages).AbsolutePath == "/v1/images/generations");
            Rejected(() => ChatApiProtocolInfo.ParseEndpoint("https://example.invalid/chat/completions", ChatApiProtocol.OpenAIImages));
            var hanhua = new ChatApiStore(root, WorkspaceKind.Hanhua);
            var custom = Path.Combine(root,"old-tools");
            var bundle = Path.Combine(root,"package","Resources","hanhua");
            Directory.CreateDirectory(custom);
            Directory.CreateDirectory(Path.Combine(bundle, "tools"));
            foreach (var tool in new[] { "workspace_api", "one_click_rm", "one_click_unity", "translate_direct" })
                File.WriteAllText(Path.Combine(bundle,"tools",tool+".py"),"");
            var original = LocalChatSettings.SafeDefaults with { HanhuaPackRoot = custom,
                HanhuaCloudConfig = "legacy.json", HanhuaPythonExe = Environment.ProcessPath! };
            var selected = hanhua.TranslationSettings(original,saved[3].ScopeId,bundle);
            var launch = HanhuaCommand.Game(selected,HanhuaEngine.Aliyun,root);
            Check(launch.Arguments.Contains(Path.Combine(bundle,"tools","one_click_rm.py")));
            Check(launch.Arguments.Contains("--output-root") && launch.Arguments.Contains(custom));
            Check(launch.Environment[HanhuaCommand.ApiScopeEnv] == saved[3].ScopeId &&
                launch.Environment[HanhuaCommand.CloudConfigEnv] == Path.Combine(root,"data","hanhua-api.bin"));
            Check(!JsonSerializer.Serialize(launch).Contains(key));
            Check(original.HanhuaCloudConfig=="legacy.json" && original.HanhuaPackRoot==custom &&
                original.HanhuaApiScope==null && original.HanhuaApiPack==null);
            Rejected(() => hanhua.TranslationSettings(original,saved[3].ScopeId,custom));
            Directory.CreateDirectory(Path.Combine(custom, "tools"));
            File.WriteAllText(Path.Combine(custom, "tools", "workspace_api.py"), "# unrelated");
            var missing = Path.Combine(root, "missing-install", "Resources", "hanhua");
            Rejected(() => hanhua.TranslationSettings(original, saved[3].ScopeId, missing));
            Rejected(() => hanhua.TranslationReviewSettings(original, missing));
            Check(hanhua.TranslationReviewSettings(original, bundle).HanhuaApiPack == bundle);
            var local = HanhuaCommand.Game(original,HanhuaEngine.LocalQwen,root);
            Check(local.Arguments.Contains(Path.Combine(custom,"tools","one_click_rm.py")) &&
                !local.Environment.ContainsKey(HanhuaCommand.ApiScopeEnv) && !local.Arguments.Contains("--output-root"));
        }
        finally { Directory.Delete(root, true); }
    }
}
