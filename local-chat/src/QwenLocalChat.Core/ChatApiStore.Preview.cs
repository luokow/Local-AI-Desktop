namespace QwenLocalChat.Core;

public sealed partial class ChatApiStore
{
    /// <summary>Resolve an editor draft without saving it. A null model requests only the directory.</summary>
    public ChatApiConnection OpenPreview(ChatApiProfile? expected, ChatApiProtocol protocol,
        string address, string key, string? model = null, ChatApiOptions? options = null)
    {
        // A preview belongs to the current edit, so check its revision even for a draft key.
        var previous = expected is null ? null : Resolve(ReadCatalog(), expected, editing: true).Service;
        var endpoint = ParseServiceEndpoint(address, protocol);
        var id = "";
        var settings = new ChatApiOptions();
        if (model is not null)
        {
            id = ChatApiProtocolInfo.ValidateModel(model, protocol);
            settings = options ?? settings;
            ChatApiProtocolInfo.ValidateOptions(settings, protocol);
        }
        key = ResolveServiceKey(previous, endpoint, protocol, key, out var sameRoute);

        ChatApiProfile? owner = null;
        if (sameRoute && previous is not null && previous.ApiKey == key && expected is not null
            && id == expected.Model && settings == expected.Options)
            owner = previous.Profile(previous.Models.Single(m => m.ScopeId == expected.ScopeId));

        // Never use a saved service identity or conversation scope for a trial request.
        var profile = new ChatApiProfile(endpoint, id, NewId()) { Protocol = protocol, Options = settings };
        return new ChatApiConnection(profile, key)
        {
            Usage = new(Path.GetDirectoryName(_path)!, _workspace, null, Trial: true) { TrialOwner = owner }
        };
    }
}
