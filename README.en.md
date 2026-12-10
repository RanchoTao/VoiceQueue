<p align="center"><img src="docs/screenshot-dark.png" alt="VoiceQueue" width="860"></p>

<h1 align="center">VoiceQueue</h1>
<p align="center"><b>AI drafts posts in your own voice. You review one queue. It posts on schedule.</b><br>
<a href="README.md">中文</a></p>

---

Most AI posting tools write like AI. VoiceQueue does one thing: **make drafts sound like you**.

- **Learns your voice** from your X archive. Drafts you approve become new examples; the reason you give when you reject one becomes a "don't write like this" rule.
- **One queue.** Edit text right on the card, press <kbd>A</kbd> to approve and <kbd>X</kbd> to reject. Dozens of drafts in a few minutes.
- **Posts on time.** Approved posts are slotted into your posting windows, respecting a daily cap and a minimum gap. Replies and quotes open X's own prefilled compose window instead of going through the API: free, and they don't look automated.
- **Zero dependencies.** Python standard library only, one local SQLite file, UI served on `127.0.0.1`.

## Quick start

```bash
git clone https://github.com/RanchoTao/VoiceQueue.git
cd VoiceQueue
python -m voicequeue          # Python 3.10+
```

Works with **no keys at all** in demo mode. Copy `.env.example` to `.env` to connect:

- a model: any OpenAI-compatible endpoint (DeepSeek by default; Qwen, Kimi, OpenRouter, local Ollama all work);
- X: four keys from an app with **Read and Write** permission at [developer.x.com](https://developer.x.com).

Then import `data/tweets.js` from your X data archive (Settings → Your account → Download an archive), or paste a dozen of your own posts.

## Safety

Hard daily cap. A send whose outcome is unknown (e.g. network dropped) is marked as such and **never retried automatically**. No links or stock phrases allowed in drafts. The local server refuses requests from other websites.

## License

[Apache-2.0](LICENSE)
