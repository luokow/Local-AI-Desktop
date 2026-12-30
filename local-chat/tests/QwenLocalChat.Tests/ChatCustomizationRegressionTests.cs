using QwenLocalChat.Core;

internal static class ChatCustomizationRegressionTests
{
    public static void Run()
    {
        var root = Path.Combine(Path.GetTempPath(), "local-ai-chat-customization-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(root);
        try
        {
            var starters = new StarterModuleStore(root);
            Require(StarterCatalog.Defaults.Select(item => item.Name).SequenceEqual(["续写小说", "润色文稿", "写视频提示词"]),
                "a new shortcut library must start with the writing, polish and video-prompt defaults");
            var video = new StarterModuleStore(root, StarterWorkspace.Video);
            var hanhua = new StarterModuleStore(root, StarterWorkspace.Hanhua);
            var image = new StarterModuleStore(root, StarterWorkspace.Image);
            Require(video.Load(out _).Select(item => item.Name).SequenceEqual(["文生视频", "图生视频", "首尾帧"])
                && hanhua.Load(out _).Select(item => item.Name).SequenceEqual(["游戏目录", "图片目录", "单张图片"])
                && image.Load(out _).Select(item => item.Name).SequenceEqual(["写实肖像", "动漫角色", "商品主图"]),
                "video, translation and image workspaces must have their own built-in shortcut modules");
            var imageCustom = image.Save(null, "我的生图", "保留原有草稿；只补充柔和侧光。");
            image.SetPinned(imageCustom.Id, true);
            image.Reorder([imageCustom.Id, "image-product", "image-anime", "image-portrait"]);
            var imageReloaded = new StarterModuleStore(root, StarterWorkspace.Image).Load(out _);
            Require(imageReloaded.Select(item => item.Id).SequenceEqual([imageCustom.Id, "image-product", "image-anime", "image-portrait"])
                && imageReloaded[0].Pinned && imageReloaded[0].Prompt == "保留原有草稿；只补充柔和侧光。"
                && new StarterModuleStore(root, StarterWorkspace.Video).Load(out _).Count == 3,
                "image shortcuts must persist their prompt, pin/order state and remain isolated from video");
            var videoCopy = video.Save(null, "我的首尾帧", "保留镜头草稿", "video-frames");
            Require(new StarterModuleStore(root, StarterWorkspace.Video).Load(out _).Single(item => item.Id == videoCopy.Id).Action == "video-frames",
                "a video shortcut must persist its selected real action alongside optional draft text");
            bool rejectedCrossWorkspaceAction = false;
            try { hanhua.Save(null, "错误动作", "", "video-image"); } catch (ArgumentException) { rejectedCrossWorkspaceAction = true; }
            Require(rejectedCrossWorkspaceAction, "a shortcut action must be validated against its workspace");
            video.Remove("video-image");
            video.Save(null, "我的视频", "描述镜头");
            Require(!new StarterModuleStore(root, StarterWorkspace.Video).Load(out _).Any(item => item.Id == "video-image")
                && new StarterModuleStore(root, StarterWorkspace.Hanhua).Load(out _).Count == 3
                && new StarterModuleStore(root).Load(out _).Count == 3,
                "editing one workspace must neither rewrite nor hide another workspace's starters");
            var custom = starters.Save(null, "拜访复盘", "只按原文整理。");
            Require(starters.Load(out _).First().Id == custom.Id,
                "a custom shortcut without a manual order must lead the unpinned default display");
            starters.SetPinned(custom.Id, true);
            var reloaded = new StarterModuleStore(root).Load(out _);
            Require(reloaded[0].Id == custom.Id && reloaded[0].Pinned, "pinned starter must remain first after reload");
            starters.SetPinned(custom.Id, false);
            Require(!new StarterModuleStore(root).Load(out _).Single(item => item.Id == custom.Id).Pinned, "unpin must persist");

            starters.SetPinned("organize", true);
            starters.SetPinned(custom.Id, true);
            var beforeReorder = starters.Load(out _).Select(item => item.Id).ToList();
            var reordered = new[] { custom.Id, "organize" }
                .Concat(beforeReorder.Where(id => id is not "organize" && id != custom.Id))
                .ToArray();
            starters.Reorder(reordered);
            var reorderedAfterRestart = new StarterModuleStore(root).Load(out _).ToArray();
            Require(reorderedAfterRestart.Select(item => item.Id).SequenceEqual(reordered),
                "dragged full shortcut order must survive restart");
            Require(reorderedAfterRestart.Take(2).All(item => item.Pinned)
                && reorderedAfterRestart.Skip(2).All(item => !item.Pinned),
                "reorder must keep pinned starters ahead of the unpinned group");
            var library = Path.Combine(root, "starter-modules.json");
            var beforeCrossing = File.ReadAllBytes(library);
            // Drag the first of two pins past an unpinned card. Regrouping
            // the result would still swap the two pins behind the user's back.
            starters.Reorder(["organize", "polish", custom.Id, "compare"]);
            Require(File.ReadAllBytes(library).SequenceEqual(beforeCrossing)
                && new StarterModuleStore(root).Load(out _).SequenceEqual(reorderedAfterRestart),
                "a rejected cross-group drag must not reorder other pins or persist a partial move");
            starters.Reorder(["organize", custom.Id, "polish", "compare"]);
            Require(new StarterModuleStore(root).Load(out _).Select(item => item.Id)
                .SequenceEqual(["organize", custom.Id, "polish", "compare"]),
                "a valid drag between two pins must still persist");

            var boundaryRoot = Path.Combine(root, "pin-boundary");
            Directory.CreateDirectory(boundaryRoot);
            var boundary = new StarterModuleStore(boundaryRoot);
            boundary.SetPinned("organize", true);
            var beforeBlockedMove = boundary.Load(out _).Select(item => item.Id).ToArray();
            boundary.Move("organize", 1);
            Require(boundary.Load(out _).Select(item => item.Id).SequenceEqual(beforeBlockedMove),
                "moving the only pinned shortcut must not leave a hidden cross-group order change");
            var attemptedCrossGroupDrag = new[] { "polish", "organize", "compare" };
            boundary.Reorder(attemptedCrossGroupDrag);
            Require(boundary.Load(out _).Select(item => item.Id).SequenceEqual(beforeBlockedMove),
                "a drag across the pinned boundary must preserve the effective visible order");
            boundary.SetPinned("organize", false);
            Require(boundary.Load(out _).Select(item => item.Id).SequenceEqual(["organize", "polish", "compare"]),
                "unpinning after a blocked move or drag must not reveal a deferred reorder");

            var sameGroupRoot = Path.Combine(root, "same-group-order");
            Directory.CreateDirectory(sameGroupRoot);
            var sameGroup = new StarterModuleStore(sameGroupRoot);
            sameGroup.Move("polish", -1);
            Require(sameGroup.Load(out _).Select(item => item.Id).SequenceEqual(["polish", "organize", "compare"]),
                "moving within one visible group must still persist the requested order");

            var legacyRoot = Path.Combine(root, "legacy");
            Directory.CreateDirectory(legacyRoot);
            File.WriteAllText(Path.Combine(legacyRoot, "starter-modules.json"),
                "{\"Version\":1,\"BuiltIns\":{},\"Custom\":[]}");
            var legacyItems = new StarterModuleStore(legacyRoot).Load(out _).Select(item => item.Id).ToArray();
            Require(legacyItems.SequenceEqual(StarterCatalog.Defaults.Select(item => item.Id)),
                "older starter data without an explicit order must retain the built-in default order");

            var upgradedRoot = Path.Combine(root, "upgraded");
            Directory.CreateDirectory(upgradedRoot);
            const string upgradedCustomId = "custom-0123456789abcdef0123456789abcdef";
            File.WriteAllText(Path.Combine(upgradedRoot, "starter-modules.json"),
                "{\"Version\":1,\"BuiltIns\":{\"organize\":{\"Name\":\"旧小说模板\",\"Prompt\":\"保留的旧提示词\",\"Removed\":false,\"Pinned\":false}},\"Custom\":[{\"Id\":\""
                + upgradedCustomId + "\",\"Name\":\"我的常用项\",\"Prompt\":\"保留的自定义提示词\",\"Pinned\":false}],\"Order\":[\"organize\",\"polish\",\"compare\",\""
                + upgradedCustomId + "\"]}");
            var upgradedItems = new StarterModuleStore(upgradedRoot).Load(out _).ToArray();
            Require(upgradedItems.Select(item => item.Id).SequenceEqual(["organize", "polish", "compare", upgradedCustomId]),
                "an explicit legacy order must not be reprioritized during the default upgrade");
            Require(upgradedItems[0].Name == "旧小说模板" && upgradedItems[0].Prompt == "保留的旧提示词"
                && upgradedItems[^1].Name == "我的常用项" && upgradedItems[^1].Prompt == "保留的自定义提示词",
                "saved built-in and custom values must remain unchanged during the default upgrade");

            var existingRoot = Path.Combine(root, "same-name");
            Directory.CreateDirectory(existingRoot);
            string config = Path.Combine(existingRoot, "starter-modules.json");
            const string oldState = """
                {"Version":1,"BuiltIns":{"organize":{"Name":"我的整理","Pinned":true},"compare":{"Prompt":"按旧表对比。"}},"Custom":[{"Id":"custom-0123456789abcdef0123456789abcdef","Name":"续写小说","Prompt":"按我的风格续写。"}]}
                """;
            File.WriteAllText(config, oldState);
            var existing = new StarterModuleStore(existingRoot);
            var prior = existing.Load(out var priorWarning);
            Require(priorWarning == null && File.ReadAllText(config) == oldState
                && prior[0].Id == "organize" && prior[0].Name == "我的整理" && prior[0].Prompt.Contains("只按原文整理")
                && prior.Single(s => s.Id == "compare").Name == "比较方案"
                && prior.Single(s => s.Id == upgradedCustomId).Prompt == "按我的风格续写。",
                "older shortcut edits must keep their original meaning and survive new names without rewriting the library");
            existing.SetPinned(upgradedCustomId, true);
            var oldAgain = new StarterModuleStore(existingRoot).Load(out var reloadWarning);
            Require(reloadWarning == null && oldAgain.Single(s => s.Id == upgradedCustomId).Pinned
                && oldAgain.Single(s => s.Id == "compare").Prompt == "按旧表对比。",
                "older library must remain writable across restart");
            var conflict = Path.Combine(root, "conflict");
            Directory.CreateDirectory(conflict);
            File.WriteAllText(Path.Combine(conflict, "starter-modules.json"), oldState.Replace("我的整理", "整理笔记").Replace("续写小说", "写视频提示词"));
            var collision = new StarterModuleStore(conflict).Load(out var conflictWarning);
            Require(conflictWarning == null && collision.Any(s => s.Id == upgradedCustomId && s.Name == "写视频提示词"),
                "a pre-existing user video shortcut must not make the whole library unreadable");
            Require(new StarterModuleStore(root).Load(out _).Any(s => s.Id == "organize" && s.Name == "续写小说"),
                "new libraries must retain their creative defaults after saving and reloading");

            var presets = new ChatInstructionPresetStore(root);
            var saved = presets.Save("按原文", "只按原文列出待办。");
            Require(new ChatInstructionPresetStore(root).Load(out _).Single().Id == saved.Id, "instruction preset must survive reload");
            presets.Remove(saved.Id);
            Require(new ChatInstructionPresetStore(root).Load(out _).Count == 0, "preset removal must persist");

            var source = Path.Combine(root, "long.txt");
            File.WriteAllText(source, new string('前', 15_001) + "末尾标记", System.Text.Encoding.UTF8);
            var policy = ChatAttachmentPolicy.SafeDefaults with { MaxCharsPerFile = 20_000 };
            var loaded = ChatAttachmentComposer.Load([source], policy);
            var fittedAttachments = ChatAttachmentContextFitter.FitAttachmentsAsync([], "总结", loaded.Attachments, 20_000, new LiteralCounter())
                .GetAwaiter().GetResult();
            var message = fittedAttachments.Message;
            Require(message.Contains("末尾标记", StringComparison.Ordinal), "long attachment tail must reach model when budget allows");
            var session = ConversationSession.Create();
            session.SystemInstruction = "只回答要点。";
            var workspace = new ConversationSessionWorkspace();
            workspace.EnsureBootstrap();
            workspace.Active.SystemInstruction = session.SystemInstruction;
            var sessions = new ConversationSessionStore(Path.Combine(root, "sessions.json"));
            sessions.Save(workspace);
            var reopened = new ConversationSessionWorkspace();
            Require(sessions.LoadInto(reopened).Restored && reopened.Active.SystemInstruction == session.SystemInstruction,
                "The session store must serialize and restore a conversation's own instruction");
            var fitted = ConversationContext.BuildAsync([], "当前问题", new LiteralCounter(), systemInstruction: session.SystemInstruction).GetAwaiter().GetResult();
            Require(fitted.Messages[0] == new ChatMessage("system", session.SystemInstruction), "session instruction must be sent as system message");

            var prefix = new[] { new ChatMessage("system", new string('规', 900)) };
            var tokenFitted = ChatAttachmentContextFitter.FitAttachmentsAsync(prefix, "问题\n", loaded.Attachments, 1_200, new LiteralCounter())
                .GetAwaiter().GetResult();
            Require(tokenFitted.Message.StartsWith($"问题{Environment.NewLine}{Environment.NewLine}<attached_file", StringComparison.Ordinal)
                && tokenFitted.Message.Contains("</attached_file>", StringComparison.Ordinal)
                && tokenFitted.OmittedAttachmentCharacters > 0 && tokenFitted.PromptTokens <= 1_200
                && tokenFitted.Message.Contains("[truncated]", StringComparison.Ordinal),
                "exact tokenizer fitting must preserve prompt and attachment boundaries while system instruction consumes context");

            var prefill = AssistantContinuation.BuildPrefillAsync(
                [new("user", "写一段"), new("assistant", "未完成")], new LiteralCounter(),
                systemInstruction: "保持正式语气。").GetAwaiter().GetResult();
            Require(prefill.Messages[0] == new ChatMessage("system", "保持正式语气。")
                && prefill.Messages[^1].Role == "assistant", "continuation prefill must retain the session instruction");

            var plan = LongFormPlanner.TryBeginSegmentedPlan("参考附件，写3000字故事");
            Require(plan is not null, "long-form request must create a segment plan");
            var segment = LongFormPlanner.BuildSegmentUserMessage(plan!, 0);
            var segmentFitted = ChatAttachmentContextFitter.FitAttachmentsAsync([], segment, loaded.Attachments, 1_200, new LiteralCounter())
                .GetAwaiter().GetResult();
            Require(segmentFitted.Message.Contains("【分段写作 第1/", StringComparison.Ordinal)
                && segmentFitted.Message.Contains("<attached_file", StringComparison.Ordinal),
                "first long-form segment must retain the segment instruction and attachment context");
        }
        finally { if (Directory.Exists(root)) Directory.Delete(root, recursive: true); }
    }

    private static void Require(bool condition, string message)
    {
        if (!condition) throw new InvalidOperationException(message);
    }

    private sealed class LiteralCounter : IPromptTokenCounter
    {
        public Task<int> CountAsync(IReadOnlyList<ChatMessage> messages, CancellationToken cancellationToken = default)
            => Task.FromResult(messages.Sum(message => message.Content.Length));
    }
}
