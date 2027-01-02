using System.Text.Json;
using QwenLocalChat.Core;

internal static partial class ChatApiDirectoryTests
{
    internal static async Task DirectoryEvidence()
    {
        using var gateway = new Gateway();
        var result = await gateway.Fetch(Chat, [new("""
            {"data":[{"id":"One","context_length":48000,"architecture":{"input_modalities":["text","image"],"output_modalities":["text"]}},{"id":"one"}]}
            """)]);
        result.Complete("One", "one");
        gateway.Unchanged();
        Check(ChatApiProtocolInfo.ModelDirectory("https://dashscope.aliyuncs.com/api/v1",
            ChatApiProtocol.DashScopeVideo).AbsoluteUri == "https://dashscope.aliyuncs.com/api/v1/models?capabilities=VG",
            "Video directory was not scoped to the VG capability");
        var video = new Route(ChatApiProtocol.DashScopeVideo, "/gw/services/aigc/video-generation/video-synthesis", "/gw/models", "Authorization");
        var list = await gateway.Fetch(video, [new("""
            {"success":true,"output":{"total":3,"page_no":1,"page_size":3,"models":[
            {"model":"text","capabilities":["TG"]},{"model":"video","capabilities":["VG"]},{"model":"unknown"}]}}
            """)]);
        list.Complete("video", "unknown");
        Check(list.List!.Declarations["video"].OutputsVideo == true && list.List.Declarations["unknown"].OutputsVideo == null,
            "Video declaration vs unknown");
        var frames = await gateway.Fetch(video, [new("""
            {"success":true,"output":{"total":3,"page_no":1,"page_size":3,"models":[
              {"model":"frames","capabilities":["VG"],"inference_metadata":{"request_modality":["Text","Image"],"response_modality":["Video"]}},
              {"model":"only-text","inference_metadata":{"response_modality":["Text"]}},
              {"model":"prompt","inference_metadata":{"request_modality":["Text"],"response_modality":["Video"]}}]}}
            """)]);
        frames.Complete("frames", "prompt");
        var clip = frames.List!.Declarations["frames"];
        var prompt = frames.List.Declarations["prompt"];
        var writing = await gateway.Fetch(Chat, [new("""
            {"success":true,"output":{"total":2,"page_no":1,"page_size":2,"models":[
              {"model":"draft","capabilities":["TG","VU"],"inference_metadata":{"request_modality":["Image","Text","Video"],"response_modality":["Text"]},
               "model_info":{"context_window":1000000,"max_input_tokens":991808,"max_output_tokens":131072}},
              {"model":"plain","capabilities":["TG"],"model_info":{"max_input_tokens":null}}]}}
            """)]);
        writing.Complete("draft", "plain");
        var draft = writing.List!.Declarations["draft"];
        Console.WriteLine($"Bailian: frame input={clip.AcceptsImages}, prompt-only image={prompt.AcceptsImages}, " +
            $"prompt output={prompt.OutputsVideo}, text input={draft.AcceptsText}, limit={draft.ContextWindowTokens} ({draft.LimitSource})");
        Check(clip is { AcceptsImages: true, ImageSource: "inference_metadata.request_modality", OutputsVideo: true }
            && prompt is { AcceptsImages: false, OutputsVideo: true }
            && list.List.Declarations["video"].AcceptsImages is null, "Declared frame, text-only and unknown input must be distinct");
        Check(draft is { AcceptsText: true, OutputsText: true, ContextWindowTokens: 991808, LimitSource: "max_input_tokens" }
            && writing.List.Declarations["plain"] is { AcceptsImages: null, AcceptsText: null, ContextWindowTokens: null },
            "The numbered directory lost its declared input, confused the limits or guessed missing fields");
        gateway.Unchanged();
        var mt = new Route(ChatApiProtocol.QwenMt, "/game/v1/chat/completions", "/game/v1/models", "Authorization");
        var game = gateway.Store(mt.Protocol);
        var manual = game.SaveModel(null, false, "Game", mt.Protocol, gateway.Origin + mt.Endpoint, "manual", Key, new());
        var languages = await gateway.Fetch(mt, [new("""
            {"success":true,"output":{"total":3,"page_no":1,"page_size":3,"models":[
              {"model":"lines","inference_metadata":{"response_modality":["Text"]},"model_info":{"max_input_tokens":4096}},
              {"model":"only-video","inference_metadata":{"response_modality":["Video"]}},{"model":"unknown"}]}}
            """)], manual);
        Console.WriteLine($"Saved translation service: {string.Join(",", languages.List!.Models)}, saved ID={game.Load()!.Model}");
        languages.Complete("lines", "unknown");
        Check(game.Load() == manual && languages.List.Declarations["lines"] is { OutputsText: true, ContextWindowTokens: 4096 }
            && languages.List.Declarations["unknown"].OutputsText == null, "Translation list changed the saved model or guessed text output");
        var store = gateway.Store();
        var profile = store.SaveModel(null, false, "A", Chat.Protocol, gateway.Origin + Chat.Endpoint, "One", Key, new());
        var oldBytes = gateway.Ciphertext();
        var local = await gateway.Fetch(Chat, [new("""
            {"data":[{"id":"One","context_length":48000,"input_modalities":["image"],
                "model_info":{"max_input_tokens":4096},"inference_metadata":{"request_modality":["Text"]}}]}
            """)], profile);
        local.Complete("One");
        Check(store.Load()!.ContextWindowTokens == null && store.Load()!.AcceptsImages == null,
            "Listing changed the saved declaration before Save");
        var facts = new ApiModelEvidence(local.List!.Declarations["One"]).WithReceipt(ApiTrialReceipt.Text);
        var saved = store.SaveModel(profile, false, "A", Chat.Protocol, profile.Endpoint.AbsoluteUri, "One", "", new(), facts);
        var original = gateway.Store().Open(profile).Profile;
        Check(original.ContextWindowTokens is 48000 && original.AcceptsImages is true && original.Evidence == facts
            && original.Evidence.Declaration?.LimitSource == "context_length" && oldBytes.SequenceEqual(gateway.Ciphertext())
            && saved.ScopeId == profile.ScopeId && saved.Revision == profile.Revision,
            "Saved model could not recover its declared limit or changed its identity");
        Check(saved == profile && saved.GetHashCode() == profile.GetHashCode(),
            "A metadata-only save changed profile comparison for an in-flight job");
        Check(result.List!.Declarations["one"] is { ContextWindowTokens: null, AcceptsImages: null },
            "Missing capability is unknown");
        var stale = store.SaveModel(profile, false, "A", Chat.Protocol, profile.Endpoint.AbsoluteUri, "One", "", new(),
            profile.Evidence);
        Check(stale.Evidence == facts, "Old editor erased a newer trial receipt");
        var renamed = store.SaveModel(original, false, "Renamed", Chat.Protocol, profile.Endpoint.AbsoluteUri, "One", "", new());
        Check(renamed.Evidence == facts, "Renaming dropped declaration");
        var sibling = store.SaveModel(renamed, true, "Renamed", Chat.Protocol, profile.Endpoint.AbsoluteUri, "two", "", new());
        Check(sibling.Evidence == new ApiModelEvidence(), "Sibling borrowed declaration");
        store.SaveModel(sibling, false, "Renamed", Chat.Protocol, profile.Endpoint.AbsoluteUri, "two", OtherKey, new());
        Check(store.LoadAll().All(x => x.Evidence == new ApiModelEvidence()), "New account inherited old checks");
        var claude = new Route(ChatApiProtocol.Anthropic, "/v1/messages", "/v1/models", "x-api-key");
        var limit = await gateway.Fetch(claude, [new("""
            {"data":[{"id":"M","max_input_tokens":100,"capabilities":{"image_input":{"supported":false}}}]}
            """)]);
        Check(limit.List!.Declarations["M"] is { ContextWindowTokens: 100, LimitSource: "max_input_tokens",
            AcceptsImages: false, ImageSource: "capabilities.image_input.supported" }, "Claude fields");
        var google = await gateway.Fetch(Gemini, [new("""
            {"models":[{"name":"models/m","inputTokenLimit":777},{"name":"models/mm","inputTokenLimit":-5}]}
            """)]);
        Check(google.List!.Declarations["m"] is { ContextWindowTokens: 777, AcceptsImages: null }
            && google.List.Declarations["mm"].ContextWindowTokens is null, "Gemini missing and invalid fields");
        var json = JsonSerializer.SerializeToElement(result.List);
        Check(json.TryGetProperty("Declarations", out var rows)
            && rows.GetProperty("One").GetProperty("ContextWindowTokens").GetInt32() == 48000
            && rows.GetProperty("One").GetProperty("AcceptsImages").GetBoolean(),
            "Listed IDs lost the service declaration (48000, image)");
    }
}
