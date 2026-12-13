---
type: 子系统概念
title: wiki CLI —— 安装、符号链接与会话通知
description: agent-is-openwiki 的 npm 包表面 —— `wiki` 命令(view / install / uninstall)、面向各宿主私有技能目录的双技能符号链接安装与原子链接替换、四个真实宿主的会话开始 wiki 通知(Claude Code SessionStart hook、pi 扩展、Codex hooks.json、opencode 插件),以及保证卸载安全的所有权检查。
tags: [agent-is-openwiki, cli, install, hooks, symlink]
generated: { by: group/free, at: 2026-12-13T10:45:51Z }
---

# wiki CLI —— 安装、符号链接与会话通知

这个 agent 的定义只是一个技能目录,包在它外面的 npm 包刻意做得很薄。它的全部安装表面就是 [`scripts/bin.cjs`](../scripts/bin.cjs)(即 `wiki` bin),install/uninstall 委托给 [`scripts/install.cjs`](../scripts/install.cjs),预览委托给 [view/](view-preview.md)。零运行时依赖 —— 只用 Node 内建模块 —— 因为交付物是提示词文件,不是代码。

```
wiki view [wiki-dir] [--port N] [--no-open]   preview any markdown directory in the browser
wiki install [claude|pi|codex|opencode|other]   symlink both skills + route a session-start wiki notice
wiki uninstall [claude|pi|codex|opencode|other] remove those symlinks and hooks
```

`wiki view` 的 `[wiki-dir]` 省略时默认**当前目录**(`let wikiDir = "."`,
view/src/cli.ts:25),预览面向任意 markdown 目录,不再只限 openwiki/ 的 wiki
(README.md:28、113-114)。target 默认 `other`(`parse()` 里 `target: "other"`,
scripts/install.cjs:50-57);已不再有
`all`——usage 文本(scripts/install.cjs:30-49)只列五个 target。

## install 实际做了什么

`wiki install` 永不复制文件,而是把包内**两个**技能目录(`SKILLS` =
`openwiki` 与 `openwiki-terms`,scripts/install.cjs:11-14)各建一条符号链接,链进**目标宿主
私有的技能目录**(`SKILL_DIRS`、`targets()`,scripts/install.cjs:59-73);四个真实宿主各装
一个会话开始通知:

| target | 技能目录(两个) | 通知 |
|---|---|---|
| `claude` | `~/.claude/skills/openwiki` 与 `~/.claude/skills/openwiki-terms` | `~/.claude/settings.json` 的 `SessionStart` hook(`installCcHook`,scripts/install.cjs:134-153) |
| `pi` | `~/.pi/agent/skills/openwiki` 与 `~/.pi/agent/skills/openwiki-terms` | 扩展 `~/.pi/agent/extensions/openwiki-wiki-context.ts`(`installPiHook`,scripts/install.cjs:177-194) |
| `codex` | `~/.codex/skills/openwiki` 与 `~/.codex/skills/openwiki-terms` | `~/.codex/hooks/openwiki-wiki.json`(`installCodexHook`,scripts/install.cjs:214-233) |
| `opencode` | `~/.config/opencode/skills/openwiki` 与 `~/.config/opencode/skills/openwiki-terms` | 插件 `~/.config/opencode/plugins/openwiki-wiki-context.ts`(`installOpencodeHook`,scripts/install.cjs:265-286) |
| `other`(默认) | `~/.agents/skills/openwiki` 与 `~/.agents/skills/openwiki-terms`(共享目录,仅 `other` target 使用) | 无 |

符号链接这一选择是承重设计:因为链接指向安装好的 npm 包内部,**`npm update -g`
一次性刷新所有宿主** —— 不存在逐宿主变旧的副本,Step 3b finalizer 探针(见
[architecture.md](architecture.md))也总是经由链接解析到当前副本。

### 原子链接

`install()`(`scripts/install.cjs:299-330`)先把两个目标各校验一遍 —— 任一位置已存在且
**不是本包的符号链接**就是硬错误("remove it first"),而且此时**一条链接都不会建**:
校验循环跑在任何 `mkdirSync`/`symlinkSync` 之前,所以第二个技能冲突不会把第一个留成
半装状态。校验通过后才逐个链接:先链接一个**临时名,再 rename 覆盖目标位置**,宿主因此
永远不会观察到技能目录短暂缺失的窗口:

```js
const tmp = `${link}.tmp-${process.pid}`;
fs.symlinkSync(SKILL_SRC, tmp, type);
fs.renameSync(tmp, link);
```

在 Windows 上符号链接是 junction,而 Windows 无法 rename 覆盖已存在的 junction,
于是回退为显式删除再重建链接。

### 所有权

`ours()`(`scripts/install.cjs:71`)决定 uninstall 可以碰什么:当链接的 `realpath`
解析到 `SKILL_SRC` 时算作我们的 —— 对悬空链接,则看原始链接文本是否解析到那里。
其他任何东西(外来目录、别人的链接)都会被跳过并报 `skipped (not ours)`。同一套所有权
逻辑保护每一个宿主集成:

- Claude Code/Codex 的 hook 按**命令串**识别:`isOurHookCommand`(scripts/install.cjs:98-113)
  接受四种——当前 base64 命令(`CC_HOOK_CMD`,scripts/install.cjs:94)、旧版引用已删除的
  `cc-session-start.cjs` 的路径命令、含 `openwiki-wiki-context` 的命令,以及旧版纯 base64 内联(解码后含 `function wikiNotice`)的命令——
  `uninstallCcHook`/`uninstallCodexHook` 因此只摘本包条目,用户其余 hook 原样保留,旧安装
  升级后也不会残留指向已删脚本的死 hook;
- pi 扩展文件只有以 marker 注释 `// agent-is-openwiki: wiki context hook` 开头才会被
  删除(scripts/install.cjs:114)—— 不带 marker 的文件不是我们的,原样保留。
- 同一套 marker 检查也挡在安装侧:同名扩展或 opencode 插件已存在且不带 marker 时,install
  直接报错退出而不是覆盖(pi: `scripts/install.cjs:200-202`;opencode: `scripts/install.cjs:295-297`)。
- 卸载只摘自己写的条目,并顺手删掉自己造成的空壳:`hooks.SessionStart` 清空后连同 `hooks`
  键一起删(`uninstallCcHook`),用户的 `model` 等键与其他 hook 条目不进不动。

## 会话开始通知

四个宿主集成存在的理由与本 wiki 自己的根级指令相同:不知道 wiki 在那里的 agent
不会去查它。检测逻辑是共享的 —— [`scripts/hooks/wiki-context.cjs`](../scripts/hooks/wiki-context.cjs)
导出 `wikiNotice(cwd)`,它只在 `<cwd>/openwiki` 存在且含至少一个 `.md` 文件时返回
通知字符串,否则返回 `null`。没有 wiki,就没有噪音。

通知本身就是一段读取指令,不是一次运行。它先让 agent 读
`<wiki>/quickstart.md` 并顺着链接往下看,并声明架构与依赖类问题以该 wiki 为准、不要从源码
重新推导;只有当用户**明确要求**生成、刷新、记录 wiki 或明确要求改某一页时,才让它加载
`openwiki` 技能并写 `openwiki/` 下的文件 —— 没有明确要求就不动。最后一行把
`glossary.md` 与 `decisions/` 指给 `openwiki-terms` 技能,与 finalizer 的非证据区排除
(见 [architecture.md](architecture.md))同口径。

通知函数以**源码内联**进所有生成的宿主工件:`NOTICE_FN = wikiNotice.toString()`
(scripts/install.cjs:18),工件因此不嵌入本包安装路径,可跨机器、跨 OS、跨包移动存活
(设计意图见 scripts/install.cjs:14-17 的注释)。这也意味着工件里的文案是一份**安装时的
快照**:改了 `wikiNotice()` 要重跑一次 `wiki install <host>` 才会落到已安装的宿主里。commit 8be210d 起,生成工件还自带
fs/path 的 import/require——内联函数丢掉了模块级 require,而 `wikiNotice` 需要它们
(`HOOK_INLINE` 首行,scripts/install.cjs:20-28;pi 扩展头部 scripts/install.cjs:174-177;
opencode 插件头部 scripts/install.cjs:262-263)。

**Claude Code** —— `wiki install claude` 向 `~/.claude/settings.json` 的 `hooks.SessionStart`
写入一条 hook,命令是 base64 内联的 `node -e`(`CC_HOOK_CMD`,scripts/install.cjs:94)。安装器先用 `isOurHookCommand` 找出既有本包条目:恰好一条且已是当前命令时原样保留(报 `already present`),否则剔除识别出的旧条目再写入当前命令(报 `refreshed`,首次为 `installed`)——升级换通知文案时是刷新而非重复注册:

```json
{ "hooks": { "SessionStart": [ { "hooks": [ { "type": "command",
  "command": "node -e \"eval(Buffer.from('<base64>','base64').toString())\"" } ] } ] } }
```

base64 是为了让内联代码不含 shell 元字符($、反引号、引号)——命令串是普通双引号
字符串(scripts/install.cjs:91-93 注释)。被内联的 `HOOK_INLINE`(scripts/install.cjs:20-28)
从 stdin 读 hook payload(无 payload 时回退 `process.cwd()`),对 `wikiNotice()` 求值——
只有存在 wiki 时,才写出 Claude Code 期望的 JSON 形状:

```json
{ "hookSpecificOutput": { "hookEventName": "SessionStart",
  "additionalContext": "OpenWiki wiki detected at <dir>. …" } }
```

**pi** —— `wiki install pi` 写 `~/.pi/agent/extensions/openwiki-wiki-context.ts`,一个
生成的扩展(受 marker 注释守卫,前文已述),它把同一个 `wikiNotice` 以源码形式内联 ——
连同它自己的 `node:fs`/`node:path` import,scripts/install.cjs:174-177 —— 并把通知追加到
系统提示词,而不是注入 context:

```ts
pi.on("before_agent_start", async (event) => {
  const notice = wikiNotice(process.cwd());
  if (notice) return { systemPrompt: event.systemPrompt + "\n\n" + notice };
});
```

返回 `systemPrompt` 而不是修改 event,是这个集成的契约:该字段是只读的,返回值是改变
它的唯一受支持方式。

**Codex** —— `wiki install codex` 写 `~/.codex/hooks/openwiki-wiki.json`,装的就是同一条
`CC_HOOK_CMD`。源码注释(scripts/install.cjs:202-204)说明缘由:Codex 会从其 config 的
hooks 目录发现 CC 形状的 hooks.json,且事件名与 Claude Code 匹配(含 `SessionStart`),
所以命令与 stdout 契约原样复用;幂等检查同样走 `isOurHookCommand`。

**opencode** —— `wiki install opencode` 写
`~/.config/opencode/plugins/openwiki-wiki-context.ts`,一个 v2 插件:`Plugin.define`
注册 session `context` hook,把通知 push 进 `event.system`(scripts/install.cjs:262-292):

```ts
await ctx.session.hook("context", async (event: any) => {
  const notice = wikiNotice(process.cwd());
  if (notice) event.system.push({ type: "text", text: notice });
});
```

插件文件同样以 marker 注释守卫(`OC_PLUGIN_MARKER` =
`// agent-is-openwiki: wiki context plugin`,scripts/install.cjs:255):uninstall 只删
带本包 marker 的文件,其他文件原样保留。

## 包布局

[`package.json`](../package.json) 恰好发布:两个技能目录(`.agents/skills/openwiki` 与
`.agents/skills/openwiki-terms`)、`scripts/bin.cjs`、`scripts/install.cjs`、
`scripts/hooks`、`scripts/openwiki-finalize.py`、`view/dist`、`docs`、`README.md`、
`LICENSE`。Node `>=18`,无运行时依赖;
devDependencies 为 `typescript` 与 `@types/node`,均不随包发布,`npm run build`
(`prepublishOnly`)用前者编译 [view/](view-preview.md)。

由此推出的发布规则:**凡改动会随安装器分发,就要给 `package.json` 的 `version` 加一版** ——
它是仓库里唯一的版本号字符串,`scripts/test_finalize.py` 把 finalizer 的 `VERSION`
常量钉在它上面;不 bump 版本的话 `npm update -g` 会报 "already at the latest version",
谁也收不到改动。

## 相关页面

- [quickstart.md](quickstart.md) —— 从用户视角看安装与运行。
- [architecture.md](architecture.md) —— 技能加载后一次 wiki 运行如何执行。
- [view-preview.md](view-preview.md) —— `wiki view` 浏览器预览。
<!-- openwiki: stale claim c1: evidence source changed: README.md; evidence source changed: README.md -->
