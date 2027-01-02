[Project home](../README.md) · [简体中文](workflows.zh-CN.md) · [Get the development source](../README.md#development)

# Local AI illustrated guide

**For development build 1.0.14.193.** If you downloaded the [1.0.12 installer](https://github.com/luokow/Local-AI-Desktop/releases/tag/v1.0.12), use the [release quick start](../README.md#quick-start). That build predates the Images workspace, per-workspace API connections and library backups.

Follow a red sailboat from a sentence in a chat to a watercolor and a shot draft. The English interface below shows the original Chinese conversation and image prompt.

[Setup](#setup) · [Chat to image](#image) · [Local edits](#edit) · [Video](#video) · [Find a draft](#drafts) · [Writing](#writing) · [Translation](#translation) · [Backup](#backup)

<a id="setup"></a>

## Set up the models you need

Open the relevant model tab in **Settings** and select **Check model environment**. You can browse history and edit saved drafts before loading a model.

- **Chat** — Go to **Text models → Add from GGUF** and select a file. For a split model, select any part. The app checks for the other parts. You can also use a text API without a GGUF.
- **Images** — Under **Image models**, check the local generator. The example uses a separately installed Qwen Image 2.1 runtime, weights and Python 3 with `py.exe`. The file `%LOCALAPPDATA%\Local AI\image-runtime.txt` must contain the absolute path of the trusted runtime folder containing `generate.py`. Reference images also require the matching vision component. Alternatively, use an OpenAI Images compatible connection.
- **Video** — Local generation requires ComfyUI, the nodes used by the workflow and compatible weights. Choose a model that accepts an opening frame for this walkthrough. The development build also supports single shots through the Wan 3.0 API on Alibaba Cloud Model Studio.
- **Translation** — Configure Python. For games and comics, select **Translation models → Script source → Bundled** to use the scripts from the app. Your work directory, dictionary and projects stay in place. Comic lettering also requires manga-image-translator.

### Check the destination before using an API

1. Open **Settings → Text models → API connection** or **… → Chat and connections → API connection** beside the chat input. Set up each other workspace in its own model tab.
2. Select a provider preset. Check the service URL and version path before entering your model ID and key. The address below is a placeholder. **Check API format** runs locally. **Test connection & list models** uses your key to contact the service. **Test model** submits a sample and may incur a charge.
3. Select **Save and use in this chat**. Saving does not send a question. Check the service and model beside the input. Open **… → Chat and connections → Review API context** to see which exchanges can accompany the next question. Select **Use local** to switch back.

[![Text model settings showing empty connection fields, three different checks and the button to use the connection in this chat](showcase/lighthouse-connection-en.png)](showcase/lighthouse-connection-en.png)

Ordinary API follow-ups can include recent consecutive exchanges on this connection. Local memories and chat instructions stay on the PC. Check the confirmation screen for a selected excerpt or single image. Image edits may send the original, references and a mask. Video requests may send frames or references. Translation sends extracted text and relevant terms in batches.

**After a disconnect**, open **API usage and requests** in the model menu. For a video with a task ID, use **Check task** in the original draft. Without an ID, check with the provider first. Stopping the wait can leave a billable job running. If two images in a batch of four were saved and the connection dropped after the third request, only the fourth is known to be unsent. [Request details and recovery in Chinese][api]

<a id="image"></a>

## Turn one sentence into a watercolor

1. Ask for two sentences, one describing a sunset, a lighthouse and a red sailboat, followed by a goodnight wish.
2. Select just the scene. Choose **Image** in the compact toolbar shown below, or **Start image draft** in the full toolbar. The goodnight wish and the unsent note about the sea breeze stay in the chat.

[![Only the scene is highlighted. The Image action sits between Video and Listen.](showcase/lighthouse-selection-en.png)](showcase/lighthouse-selection-en.png)

3. In **Images**, check the prompt, dimensions and model. Select **Generate**. You can also paste the original prompt directly into Images.

> 落日把橘红的光泼进海里，白色灯塔静立岸边，红帆小舟的倒影在水面轻轻晃动，像一幅未干透的水彩

The passage describes orange sunset light spilling into the sea, a white lighthouse and the wavering reflection of a red sailboat in a watercolor that is still wet.

[![The finished watercolor, its seed and generation settings, with image actions on the right](showcase/lighthouse-watercolor-en.png)](showcase/lighthouse-watercolor-en.png)

Qwen4 35B-A3B wrote the passage and Qwen Image 2.1 rendered this 1024 × 1024 image locally. The line just under the result describes that image. The input bar shows settings for the next request.

<details>
<summary>What if the chat model is locked?</summary>

If you want to free the chat model, use the unlock control beside the model on the Images page, then select **Generate** again. Unlocking does not resubmit. To keep the chat model loaded, leave the image as a draft.

[![Chinese interface during the original run. The unlock control is beside the model selector and Generate is at the far right.](showcase/lighthouse-unlock-zh.png)](showcase/lighthouse-unlock-zh.png)

When resources conflict, Local AI can release an idle, unlocked chat model it started before beginning generation. It keeps busy, queued and externally managed services. Changing tabs alone does not unload a model. The running timer includes preparation. The time under the image comes from the generator.

</details>

<a id="edit"></a>

## Change one sail or start the next picture

**Change the color of the right sail.** Choose **Local edit**, outline the triangular sail and zoom in with the mouse wheel. Use **Eraser · subtract** to remove excess selection. Scroll down and describe the change, for example, “Make the right sail navy blue. Keep the watercolor texture.” Choose **Prepare revision**, check the area and model, then generate. The screenshot shows the selection stage.

<p align="center"><a href="showcase/lighthouse-local-edit-en.png"><img src="showcase/lighthouse-local-edit-en.png" width="420" alt="The selection follows the right sail and leaves the hull, second sail, water and lighthouse outside"></a></p>

**Try another version** with **Revise**. For a new scene, use **Save part** to keep material, then **Next image**. Open **Versions** to choose a version for each picture and arrange the series. Check characters, clothing and objects across images before using the series.

**Share a picture** with **Export**. To keep editing on another machine, choose **More → Save picture and recipe** and check which references are available. On smaller windows look under **More** for collapsed actions.

<a id="video"></a>

## Make the watercolor your opening frame

1. On the chosen picture, select **To video**. The new shot draft uses that image as its first frame. Write the action in the new draft.
2. Check the composition on the left. On the right, describe the subject and camera separately. Try “The red sailboat drifts left, trailing a fine wake.” Then add “Pull back slowly, keeping the lighthouse and boat in view.”
3. Open **Settings** in the shot panel to check the dimensions and duration before selecting **Generate**. The ten seconds below are planned. The preview shows the opening image only.

[![Video draft with the original lighthouse image on the left and separate action and camera directions on the right](showcase/lighthouse-shot-en.png)](showcase/lighthouse-shot-en.png)

**Plan several shots.** Arrange at least two images in **Versions**. Select **Works → Storyboard from this series** and set the action, camera and duration for each shot. **Render still preview** creates a timed MP4 of stills. For motion, choose **Shooting draft** with a first-frame model. Enable **Pause after each shot for review** to check each one before proceeding.

**Retake a single shot.** Pick a frame from a film, choose **Edit image**, then bring it back to compare and adopt. Prepare the selected shot for a retake using the revised opening frame and add motion instructions. See the [three-shot example](../README.md#video-creation) for a film that kept the other two shots.

<a id="drafts"></a>

## Return to the source or try another ending

[![More menu with Save picture and recipe and Open source chat](showcase/lighthouse-return-en.png)](showcase/lighthouse-return-en.png)

For an image started from chat, **More → Open source chat** returns to the conversation that supplied the prompt, including the unsent draft. The **Chat** tab opens the most recent conversation. These destinations can differ if you worked on another chat in between.

[![A recent conversation titled The lighthouse at sunset sits below a separate Branch chat button](showcase/lighthouse-branch-en.png)](showcase/lighthouse-branch-en.png)

- **Edit the original** by selecting its title in the recent list or opening it from **History**.
- **Try a different ending** with **Branch chat**. Check the title beside the button. The new conversation includes the previous exchange and unsent draft. The original stays intact.
- **Reuse material** with **New shot draft**, **New translation** or **New image draft**. These use the last frame of a usable clip, the source and glossary, or a home inspiration or available image, respectively. Shortcuts appear when a source is available. Opening a draft does not submit it.

<a id="writing"></a>

## Assemble a manuscript from several replies

1. Select a passage and choose **Draft** or **Add to draft**. Repeat with passages from other replies. Open **… → Current draft** to check the source, reorder sections and edit. **Export text** saves the assembled Markdown body.
2. For a longer work, open **Current draft → Chapters and export → Import TXT / MD**. Preview chapter breaks before choosing **Save trials**. Keep revisions as trials, then use **Arrange & export** to select chapters and set the order.
3. Use **… → References → Local documents** to search files and verify the matching passage. **Read public webpage** lets you fetch a page or paste an excerpt. Pasted material is marked as unverified online.
4. To share just a section with an API, select it in a chapter and choose **Send excerpt to API**. Optionally include one pinned reference card. Review the text, card version and destination before sending. [Writing and revision guide in Chinese][draft]

<a id="translation"></a>

## Review comics, games, documents and subtitles

**Comics.** Open a finished image task and choose **Review images**. Select a bubble on the left and check the original and adjacent dialogue on the right. After editing, choose **Save here → Preview redraw → Write page**. The first two actions leave the finished page unchanged. Use **Proof sheets** to exchange CSV files and accept individual corrections.

[![Moonlit Post in the Chinese review window with the third bubble selected and its text in the right pane](showcase/comic-review.png)](showcase/comic-review.png)

This earlier example comes from 1.0.14.81. A person supplied the translations. [Japanese page](showcase/comic-ja.png) · [Chinese result](showcase/comic-zh.png)

**Games.** Start with a copy. For RPG Maker MV/MZ, scope glossary terms to a character or scene as needed. After translation, select **Review text** and check the speaker, file and branch. For a single occurrence, choose **Save here → Write to Chinese copy**, then revisit the scene to check wrapping and choices. After an update, use **Compare versions** to select earlier edits. Character restrictions require compatible local RPG scripts. Cloud translation uses ordinary glossary entries. [Localization details in Chinese][review]

**Documents.** Under **Translation → More → Document translation**, import DOCX, TXT or Markdown. Review each paragraph or table position. Use **Next unreviewed**, then **Choose folder and save copy**. Only confirmed segments replace the original text.

**Subtitles.** In Translation, open **Works → Translations → Import SRT track**. Check timings and wording, lock your corrections and choose **Export full SRT**. Text burned into the picture requires a separate edit.

<a id="backup"></a>

## Move one work or restore a library

To take a single project, open it in **Works → My works** and select **Package work or relink media**. Review missing items. If files moved, select a folder to search. A matching filename alone cannot substitute for the original content.

<p align="center"><a href="showcase/lighthouse-library-en.png"><img src="showcase/lighthouse-library-en.png" width="490" alt="Back up and import offers full backup, copy verification, chat history import and reopening a restored copy"></a></p>

For the whole library, select **My works → Back up and import → Back up library**. Review the list before sharing. It can include archived and deleted records, attachments, untranslated originals and saved OCR corrections. On the destination PC, choose **Verify and restore a copy**, preview the contents and select a new directory. Use **Reopen restored copy** to check drafts, pictures and versions. The current library stays in place. Configure provider keys separately.

[Project home](../README.md) · [More features and limits in Chinese][directory]

[api]: https://github.com/luokow/Local-AI-Desktop/blob/feat/settings-gallery-column/local-chat/docs/chat-api.md
[draft]: https://github.com/luokow/Local-AI-Desktop/blob/feat/settings-gallery-column/local-chat/docs/chat-edit-and-reuse.md
[review]: https://github.com/luokow/Local-AI-Desktop/blob/feat/settings-gallery-column/hanhua/README.md#本地翻译后的复核
[directory]: https://github.com/luokow/Local-AI-Desktop/blob/feat/settings-gallery-column/local-chat/docs/2026-12-31-local-ai-gap-followup.md
