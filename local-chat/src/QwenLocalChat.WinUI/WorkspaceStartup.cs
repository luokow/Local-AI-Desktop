using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

// Only the primary instance reaches this point. Overlap independent file reads
// with WinUI initialization and let both windows share one appearance snapshot.
// No worker uses a dispatcher. Each result is joined at its first consumer
// so startup never paints the default palette or opens the wrong workspace.
internal sealed class WorkspaceStartup(AppPaths paths)
{
    public AppPaths Paths { get; } = paths;
    public Task<StartupAppearance> Appearance { get; } =
        Task.Run(() => StartupAppearance.Load(paths.LocalChatRoot));
    public Task<StartupSettings> Settings { get; } =
        Task.Run(() => StartupSettings.Load(paths));
    public Task<StartupReading> Reading { get; } = Task.Run(() => StartupReading.Load(paths.LocalChatRoot));

    public static WorkspaceStartup? Discover()
    {
        try { return new WorkspaceStartup(AppPaths.Discover()); }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException or InvalidOperationException)
        {
            // Allow the normal workspace recovery page to resolve a new path.
            System.Diagnostics.Trace.WriteLine(error);
            return null;
        }
    }
}

// Keep the store that actually read the file, including its failed-read state.
internal sealed record StartupReading(ReadingLayoutStore Store, ReadingLayoutLoadResult Result)
{
    public static StartupReading Load(string root)
    {
        var store = new ReadingLayoutStore(Path.Combine(root, "data", "reading-layout.json"));
        return new(store, store.Load());
    }
}

internal sealed record StartupAppearance(AppearanceStore Store, AppearancePreferences Preferences, string? Warning)
{
    public static StartupAppearance Load(string root)
    {
        var store = new AppearanceStore(Path.Combine(root, "data"));
        var preferences = store.Load(out var warning);
        return new(store, preferences, warning);
    }
}

internal sealed record StartupSettings(
    SettingsStore Store, ModelServiceConfigStore ModelStore,
    ModelProfileCatalogStore TextStore, VideoModelProfileCatalogStore VideoStore,
    ModelProfileCatalog Text, VideoModelProfileCatalog Video,
    ModelServiceConfig Service, LocalChatSettings Settings, string? Warning)
{
    public static StartupSettings Load(AppPaths paths)
    {
        // Migration, profile selection and normalization have a strict order.
        // A recovery attempt runs this same sequence with freshly discovered paths.
        var store = new SettingsStore(paths.SettingsFile);
        var modelStore = new ModelServiceConfigStore(paths.ProjectRoot, paths.ModelServiceConfigFile);
        var model = modelStore.LoadOrMigrate(paths.SettingsFile);
        var textStore = new ModelProfileCatalogStore(paths.ProjectRoot, paths.ModelProfilesFile);
        var text = textStore.Load();
        var videoStore = new VideoModelProfileCatalogStore(paths.ProjectRoot, paths.VideoModelProfilesFile);
        var video = videoStore.Load();
        var loaded = store.Load();
        var selectedText = text.Resolve(loaded.Settings.SelectedTextProfileId);
        var selectedVideo = video.Resolve(loaded.Settings.SelectedVideoProfileId);
        var service = selectedText.Service;
        // A fresh installation may have a seeded profile without a GGUF.
        if (!store.ReadPending && service.Validate(checkFiles: true, projectRoot: paths.ProjectRoot).Count == 0)
            modelStore.Save(service);
        var settings = loaded.Settings with
        {
            SelectedTextProfileId = selectedText.Id,
            SelectedVideoProfileId = selectedVideo.Id,
        };
        settings = settings.WithModelService(service);
        if (!store.ReadPending && (model.Migrated
            || !string.Equals(loaded.Settings.SelectedTextProfileId, selectedText.Id, StringComparison.Ordinal)
            || !string.Equals(loaded.Settings.SelectedVideoProfileId, selectedVideo.Id, StringComparison.Ordinal)))
            store.Save(settings);
        return new(store, modelStore, textStore, videoStore, text, video, service, settings, loaded.Warning);
    }
}
