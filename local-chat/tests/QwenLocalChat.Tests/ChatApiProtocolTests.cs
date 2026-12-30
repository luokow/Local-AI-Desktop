using QwenLocalChat.Core;

internal static class ChatApiProtocolTests
{
    public static void EndpointShapes()
    {
        var address = "https://edge.example/proxy/v1/";
        foreach (var (protocol, tail) in new[]
        {
            (ChatApiProtocol.OpenAIChat, "chat/completions"),
            (ChatApiProtocol.ChatCompletions, "chat/completions"),
            (ChatApiProtocol.XApiKeyChat, "chat/completions"),
            (ChatApiProtocol.Anthropic, "messages"),
            (ChatApiProtocol.Gemini, ""),
            (ChatApiProtocol.Responses, "responses"),
            (ChatApiProtocol.AzureOpenAI, "chat/completions")
        })
        {
            var uri = ChatApiProtocolInfo.ParseEndpoint(address, protocol);
            Check(uri.AbsoluteUri == (address + tail).TrimEnd('/'));
            Check(ChatApiProtocolInfo.ParseEndpoint(uri.AbsoluteUri, protocol).AbsoluteUri == uri.AbsoluteUri);
            foreach (var input in new[] { "http://cloud.example/v1", "https://cloud.example/a?key=sentinel",
                         "https://user:pass@cloud.example", "http://127.1/v1", "https://cloud.example/#key",
                         "https://cloud.example/%0A", "file:///D:/chat" })
                Reject(() => ChatApiProtocolInfo.ParseEndpoint(input, protocol));
        }
        Check(ChatApiProtocolInfo.ParseEndpoint("https://east.openai.azure.com", ChatApiProtocol.AzureOpenAI)
            .AbsoluteUri == "https://east.openai.azure.com/openai/v1/chat/completions");
        Check(ChatApiProtocolInfo.ParseEndpoint("https://api.anthropic.com", ChatApiProtocol.Anthropic)
            .AbsoluteUri == "https://api.anthropic.com/v1/messages");
        Check(ChatApiProtocolInfo.ParseEndpoint("http://127.0.0.1:9876/to", ChatApiProtocol.Gemini)
            .AbsoluteUri == "http://127.0.0.1:9876/to");
        Reject(() => ChatApiProtocolInfo.ParseEndpoint("https://host.invalid/v1/messages", ChatApiProtocol.Responses));
        Reject(() => ChatApiProtocolInfo.ParseEndpoint("https://host.invalid/v1/models/query:generateContent", ChatApiProtocol.Gemini));
        Reject(() => ChatApiProtocolInfo.ParseEndpoint(address, (ChatApiProtocol)800));
        foreach (var tail in new[] { "/responses/models", "/messages/models", "/models/models", "/models/m:generateContent" })
            Reject(() => ChatApiProtocolInfo.ParseEndpoint("https://gateway.invalid" + tail, ChatApiProtocol.Gemini));
    }

    public static void ParameterBoundaries()
    {
        Check(ChatApiProtocolInfo.ValidateModel("models/gemini-example.5-001", ChatApiProtocol.Gemini)
              == "gemini-example.5-001");
        foreach (var path in new[] { ".", "..", "/other", "a%2fb", "a?x", "a#b", "a/b", "a:b", "a\\b", "models/", "a\nb" })
            Reject(() => ChatApiProtocolInfo.ValidateModel(path, ChatApiProtocol.Gemini));
        Check(ChatApiProtocolInfo.ValidateModel(" some-team/external:model ", ChatApiProtocol.ChatCompletions)
              == "some-team/external:model");
        foreach (var protocol in Enum.GetValues<ChatApiProtocol>())
        {
            ChatApiProtocolInfo.ValidateOptions(new(), protocol);
            ChatApiProtocolInfo.ValidateOptions(new(1, 0, false), protocol);
            ChatApiProtocolInfo.ValidateOptions(new(2048, 0.7, true), protocol);
            foreach (var bad in new[] { new ChatApiOptions(0), new(-1), new(null, double.NaN),
                         new(null, double.PositiveInfinity), new(null, -0.1), new(null, 2.1) })
                Reject(() => ChatApiProtocolInfo.ValidateOptions(bad, protocol));
        }
        Reject(() => ChatApiProtocolInfo.ValidateOptions(new(null, 1.1), ChatApiProtocol.Anthropic));
    }

    private static void Check(bool ok)
    {
        if (!ok) throw new Exception("Unexpected API route or option.");
    }

    private static void Reject(Action test)
    {
        try { test(); }
        catch (ArgumentException e) when (!e.Message.Contains("sentinel", StringComparison.Ordinal)) { return; }
        throw new Exception("Invalid API input was accepted or included in the error.");
    }
}
