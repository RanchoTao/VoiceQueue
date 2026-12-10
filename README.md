<p align="center"><img src="docs/screenshot-light.png" alt="VoiceQueue" width="860"></p>

<h1 align="center">VoiceQueue</h1>
<p align="center"><b>AI 学你说话写推文，你只审一个队列，批准的它按时发。</b><br>
<a href="README.en.md">English</a></p>

---

大多数 AI 发帖工具写出来的东西一眼就是 AI：总结腔、营销腔、金句腔。VoiceQueue 只做一件事：**让稿子听起来像你本人**。

- **学你的语气**：导入你的推特存档，它从你写过的帖子里学说话方式。你批准的稿子会变成新样本，你退回时写的理由会变成“别再这么写”的规则。越用越像你。
- **一个队列**：所有稿子都进同一个待审队列。直接在卡片上改字，键盘 <kbd>A</kbd> 批准、<kbd>X</kbd> 退回，几十条几分钟审完。
- **按时发出**：批准的帖子自动排进你设的发帖时段，遵守每日上限和最小间隔。回复和引用不走接口，一键在 X 里打开预填好的发帖框，你自己点发送：免费、不会被判定为机器回复。
- **零依赖**：只用 Python 标准库，不用 `pip install` 任何东西，数据存在本地一个 SQLite 文件里，界面只在本机 `127.0.0.1` 打开。

## 五分钟跑起来

```bash
git clone https://github.com/RanchoTao/VoiceQueue.git
cd VoiceQueue
python -m voicequeue          # 需要 Python 3.10+
```

浏览器会自动打开。**不填任何密钥也能用**：写手和发送都是演示模式，可以先把整个流程点一遍。

### 接上模型（真写）

复制 `.env.example` 为 `.env`，填一个兼容 OpenAI 格式的接口。默认是 DeepSeek，一条稿子不到一分钱：

```ini
VQ_LLM_API_KEY=sk-...
VQ_LLM_BASE_URL=https://api.deepseek.com
VQ_LLM_MODEL=deepseek-chat
```

通义千问、Kimi、OpenRouter、本地 Ollama（`http://127.0.0.1:11434/v1`）都可以，换地址和模型名就行。

### 接上 X（真发）

在 [X 开发者后台](https://developer.x.com) 建一个应用，权限设为 **Read and Write**，生成四个密钥填进 `.env`：

```ini
X_API_KEY=...
X_API_SECRET=...
X_ACCESS_TOKEN=...
X_ACCESS_SECRET=...
```

没填齐之前，“发送”只会在本地标记为已发（演示），不会碰你的账号。

### 教它你的语气

X 的「设置 → 你的账号 → 下载数据存档」，解压后把 `data/tweets.js` 拖进左边“导入推特存档”。转发会被自动跳过。没有存档的话，点“粘贴”贴十几条你自己写的帖子也行。

## 怎么用

| 你想 | 做法 |
|---|---|
| 把一个想法写成帖子 | 左边输入框写一句，选“短帖”，点“写” |
| 让它自己找话题 | 输入框留空直接点“写”，它从你常聊的话题出发 |
| 回复或引用别人 | 选“回复”或“引用”，贴原帖链接和内容 |
| 每天自动备稿 | 设置里“队列里至少备几条”填个数，它会每小时补一次 |
| 完全托管 | 设置里“几小时没人退回就自动发”填个数（默认 0，不开） |

**安全底线**：每天发帖有硬上限；发送结果不确定（比如网络中断）时会标成“不确定是否发出”，**绝不自动重发**，等你去 X 上看一眼再点确认；稿子里不允许出现链接和套话；本地服务拒绝来自其他网站的请求。

## 它是怎么写的

每次写稿，提示里会放进：你的自我介绍、随机抽取的你本人帖子、你最近批准的稿子、你退回过的稿子和理由、最近已经写过的内容（防重复）。模型写完后还要过一道检查：长度（按 X 的规则，中文算 2）、链接、套话、禁用词、和近期内容的相似度。不合格的直接丢掉，不进队列。

代码一共不到一千五百行，核心在 [`voicequeue/writer.py`](voicequeue/writer.py)。

## 开发

```bash
pip install pytest
python -m pytest
```

## 来历

VoiceQueue 是从 [RanchoMedia](https://github.com/RanchoTao/RanchoMedia)（我的个人多平台内容系统）里拆出来的 X 部分，重写成了任何人都能直接用的样子。

## 许可

[Apache-2.0](LICENSE)
