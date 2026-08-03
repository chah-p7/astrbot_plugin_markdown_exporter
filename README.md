# AstrBot Markdown 文档生成器 v1.3.0

## 新增读取功能

### 手动命令

```text
/md列表
/读取md 最新
/读取md 文件名.md
```

### 自然语言自主调用

```text
读取刚才生成的 Markdown 并总结。
列出已有的 md 文档。
读取“某文件.md”，根据它继续扩写。
```

插件注册三个 LLM 工具：

- `create_markdown_document`
- `read_markdown_document`
- `list_markdown_documents`

## 安全设计

读取工具只允许访问插件配置的 `output_dir` 中的 `.md` 文件：

- 不接受任意绝对路径；
- 自动移除目录部分；
- 防止 `../` 目录穿越；
- 超长内容按 `max_read_chars` 截断。

因此不需要开启 AstrBot 的内置电脑/文件系统能力。

## 安装

上传 ZIP 到 AstrBot WebUI 插件管理，卸载旧版后安装本版并重启 AstrBot。

## 注意

当前版本读取的是插件目录中已经存在的 Markdown。QQ 上传附件的下载方式会因
OneBot/NapCat 与 AstrBot 版本而不同，因此暂未自动读取用户新上传的 `.md` 附件。
可以先把附件放入配置的共享目录，再用 `/读取md 文件名.md`。
