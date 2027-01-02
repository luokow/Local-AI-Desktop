using System.Security.Cryptography;
using System.Text.Json;

namespace QwenLocalChat.Core;

public sealed partial class ChatApiStore
{
    // Version 2 readers reject even one extra property. Keep a separate encrypted index
    // keyed only by the catalog's random scope. A damaged index never harms the keys.
    private string EvidencePath => _path + ".facts";

    private List<Service> AttachEvidence(List<Service> services)
    {
        try
        {
            if (PresetFile.ReadBytes(EvidencePath) is not { } bytes) return services;
            var clear = UserProtection.Transform(bytes, protect: false);
            Dictionary<string, ApiModelEvidence>? index;
            try { index = JsonSerializer.Deserialize<Dictionary<string, ApiModelEvidence>>(clear); }
            finally { CryptographicOperations.ZeroMemory(clear); }
            if (index is null) return services;
            foreach (var service in services)
                for (int i = 0; i < service.Models.Count; i++)
                {
                    var model = service.Models[i];
                    if (index.GetValueOrDefault(model.ScopeId) is { } facts)
                        service.Models[i] = model with { Evidence = facts };
                }
        }
        catch (Exception error) when (error is CryptographicException or IOException or UnauthorizedAccessException or JsonException)
        {
            // The optional capability fields stay unknown, even on an older catalog.
        }
        return services;
    }

    private void WriteEvidence(IEnumerable<Service> services, IEnumerable<ModelEntry> original)
    {
        // Stage additions before catalog replacement. Both the old and new scopes are
        // readable if replacement fails. Obsolete scopes drop out on the next save.
        var rows = original.Concat(services.SelectMany(s => s.Models));
        var index = new Dictionary<string, ApiModelEvidence>();
        foreach (var row in rows)
            if (row.Evidence != new ApiModelEvidence()) index[row.ScopeId] = row.Evidence;
            else index.Remove(row.ScopeId);
        if (index.Count == 0 && !File.Exists(EvidencePath)) return;
        var clear = JsonSerializer.SerializeToUtf8Bytes(index);
        try { WriteProtected(EvidencePath, UserProtection.Transform(clear, protect: true)); }
        finally { CryptographicOperations.ZeroMemory(clear); }
    }
}
