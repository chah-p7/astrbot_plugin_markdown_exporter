from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

import astrbot.api.message_components as Comp
from astrbot.api import AstrBotConfig, logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star


class MarkdownExporter(Star):
    """生成、保存、发送和安全读取 Markdown 文档。"""

    def __init__(self, context: Context, config: AstrBotConfig):
        super().__init__(context)
        self.context = context
        self.config = config

        configured_dir = str(config.get("output_dir", "")).strip()
        self.output_dir = (
            Path(configured_dir).expanduser()
            if configured_dir
            else Path("data/plugin_data/astrbot_plugin_markdown_exporter")
        )
        self.output_dir.mkdir(parents=True, exist_ok=True)

    # ---------- 通用辅助 ----------

    @staticmethod
    def _extract_argument(message: str) -> str:
        message = (message or "").strip()
        return re.sub(r"^/?\S+\s*", "", message, count=1, flags=re.S).strip()

    @staticmethod
    def _safe_filename(name: str) -> str:
        name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", name).strip(" .")
        name = re.sub(r"\s+", "_", name)
        if not name.lower().endswith(".md"):
            name += ".md"
        return name[:100]

    @staticmethod
    def _strip_outer_code_fence(text: str) -> str:
        text = (text or "").strip()
        match = re.fullmatch(
            r"```(?:markdown|md)?\s*\n(?P<body>[\s\S]*?)\n```",
            text,
            flags=re.IGNORECASE,
        )
        return match.group("body").strip() if match else text

    def _make_path(self, title: str) -> Path:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        return self.output_dir / self._safe_filename(f"{title}_{timestamp}")

    def _max_read_chars(self) -> int:
        value = int(self.config.get("max_read_chars", 50000))
        return max(1000, value)

    def _max_tool_content_chars(self) -> int:
        value = int(self.config.get("max_tool_content_chars", 50000))
        return max(1000, value)

    def _markdown_files(self) -> list[Path]:
        return sorted(
            (
                p for p in self.output_dir.glob("*.md")
                if p.is_file()
            ),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )

    def _resolve_markdown(self, file_name: str) -> Path:
        """仅允许访问 output_dir 内的 Markdown，阻止目录穿越。"""
        value = (file_name or "").strip()

        if not value or value.lower() in {"latest", "最新", "最近"}:
            files = self._markdown_files()
            if not files:
                raise FileNotFoundError("当前还没有 Markdown 文档。")
            return files[0]

        candidate_name = Path(value).name
        if not candidate_name.lower().endswith(".md"):
            candidate_name += ".md"

        candidate = (self.output_dir / candidate_name).resolve()
        root = self.output_dir.resolve()

        if candidate.parent != root:
            raise PermissionError("只能读取插件 Markdown 目录中的文件。")
        if not candidate.exists() or not candidate.is_file():
            raise FileNotFoundError(f"找不到文档：{candidate_name}")
        return candidate

    def _read_markdown(self, file_name: str) -> tuple[Path, str, bool]:
        path = self._resolve_markdown(file_name)
        content = path.read_text(encoding="utf-8", errors="replace")
        limit = self._max_read_chars()
        truncated = len(content) > limit
        if truncated:
            content = content[:limit]
        return path, content, truncated

    async def _write_and_send(
        self,
        event: AstrMessageEvent,
        title: str,
        content: str,
    ):
        content = self._strip_outer_code_fence(content)
        if not content.strip():
            raise ValueError("Markdown 内容为空。")

        path = self._make_path(title)
        path.write_text(content.rstrip() + "\n", encoding="utf-8")
        path = path.resolve()

        logger.info("Markdown 文档已生成：%s", path)
        await event.send(
            event.chain_result(
                [
                    Comp.Plain(f"Markdown 已生成：{path.name}"),
                    Comp.File(file=str(path), name=path.name),
                ]
            )
        )
        return path

    # ---------- LLM 自主工具 ----------

    @filter.llm_tool(name="create_markdown_document")
    async def create_markdown_document(
        self,
        event: AstrMessageEvent,
        title: str,
        content: str,
    ):
        """创建 Markdown 文档并发送到当前聊天。

        当用户明确要求把当前讨论、回答、笔记或资料整理成 Markdown
        文件、md 附件或文档并发送时，必须调用本工具。本工具已获准
        创建插件目录中的临时 Markdown 文件并发送，不要声称文件功能
        被禁用，也不要改用内置电脑文件工具。

        Args:
            title(string): 文档标题，不包含扩展名。
            content(string): 根据当前聊天上下文整理出的完整 Markdown 正文。
        """
        if len(content or "") > self._max_tool_content_chars():
            return (
                "正文过长，未创建文件。请缩短到 "
                f"{self._max_tool_content_chars()} 字符以内，或分卷创建。"
            )

        try:
            path = await self._write_and_send(event, title, content)
            return f"文档已成功创建并发送：{path.name}"
        except Exception as exc:
            logger.exception("LLM 工具创建 Markdown 失败")
            return f"创建 Markdown 失败：{exc}"

    @filter.llm_tool(name="read_markdown_document")
    async def read_markdown_document(
        self,
        event: AstrMessageEvent,
        file_name: str,
    ):
        """读取插件生成目录中的 Markdown 文档。

        当用户要求查看、读取、总结、继续编辑先前生成的 Markdown，
        或询问某个 md 文档内容时，调用本工具。只能读取本插件目录，
        不得声称需要开启内置文件功能。file_name 传“最新”可读取最近
        生成的文档。

        Args:
            file_name(string): Markdown 文件名；传“最新”读取最近文档。
        """
        try:
            path, content, truncated = self._read_markdown(file_name)
            suffix = (
                f"\n\n[提示：文件超过读取上限，只读取了前 "
                f"{self._max_read_chars()} 个字符。]"
                if truncated else ""
            )
            return (
                f"文件名：{path.name}\n"
                f"Markdown 内容如下：\n\n{content}{suffix}"
            )
        except Exception as exc:
            logger.warning("读取 Markdown 失败：%s", exc)
            return f"读取 Markdown 失败：{exc}"

    @filter.llm_tool(name="list_markdown_documents")
    async def list_markdown_documents(self, event: AstrMessageEvent):
        """列出插件目录中可读取的 Markdown 文档。

        当用户不知道文件名，要求查看已有 md 文档、最近生成的文档，
        或需要选择一个文档读取时，调用本工具。

        Args:
        """
        files = self._markdown_files()
        if not files:
            return "当前没有可读取的 Markdown 文档。"

        max_items = int(self.config.get("max_list_items", 20))
        lines = []
        for index, path in enumerate(files[:max_items], 1):
            stat = path.stat()
            time_text = datetime.fromtimestamp(stat.st_mtime).strftime(
                "%Y-%m-%d %H:%M:%S"
            )
            lines.append(
                f"{index}. {path.name}（{stat.st_size} 字节，{time_text}）"
            )
        return "可读取的 Markdown 文档：\n" + "\n".join(lines)

    # ---------- 手动命令 ----------

    @filter.command("保存md")
    async def save_markdown(self, event: AstrMessageEvent):
        content = self._extract_argument(event.message_str)
        if not content:
            yield event.plain_result(
                "用法：/保存md Markdown正文"
            )
            return

        heading = re.search(r"^#\s+(.+)$", content, flags=re.MULTILINE)
        title = heading.group(1).strip() if heading else "Markdown文档"

        try:
            await self._write_and_send(event, title, content)
        except Exception as exc:
            logger.exception("保存 Markdown 失败")
            yield event.plain_result(f"保存失败：{exc}")

    @filter.command("生成md")
    async def generate_markdown(self, event: AstrMessageEvent):
        request = self._extract_argument(event.message_str)
        if not request:
            yield event.plain_result(
                "用法：/生成md 文档要求"
            )
            return

        try:
            provider_id = await self.context.get_current_chat_provider_id(
                umo=event.unified_msg_origin
            )
            if not provider_id:
                yield event.plain_result("当前会话没有可用聊天模型。")
                return

            prompt = (
                "请把用户要求整理成完整 Markdown 文档。"
                "只输出 Markdown 正文，不要把全文包在代码围栏中。\n\n"
                f"用户要求：{request}"
            )
            response = await self.context.llm_generate(
                chat_provider_id=provider_id,
                prompt=prompt,
            )
            content = self._strip_outer_code_fence(
                response.completion_text or ""
            )
            await self._write_and_send(
                event,
                request.splitlines()[0][:30],
                content,
            )
        except Exception as exc:
            logger.exception("生成 Markdown 失败")
            yield event.plain_result(f"生成失败：{exc}")

    @filter.command("读取md")
    async def read_markdown_command(self, event: AstrMessageEvent):
        file_name = self._extract_argument(event.message_str) or "最新"
        try:
            path, content, truncated = self._read_markdown(file_name)
            suffix = (
                f"\n\n[内容过长，仅显示前 {self._max_read_chars()} 个字符]"
                if truncated else ""
            )
            yield event.plain_result(
                f"《{path.name}》\n\n{content}{suffix}"
            )
        except Exception as exc:
            yield event.plain_result(f"读取失败：{exc}")

    @filter.command("md列表")
    async def list_markdown_command(self, event: AstrMessageEvent):
        files = self._markdown_files()
        if not files:
            yield event.plain_result("当前没有 Markdown 文档。")
            return

        max_items = int(self.config.get("max_list_items", 20))
        lines = []
        for index, path in enumerate(files[:max_items], 1):
            stat = path.stat()
            lines.append(
                f"{index}. {path.name}（{stat.st_size} 字节）"
            )
        yield event.plain_result(
            "Markdown 文档列表：\n" + "\n".join(lines)
        )

    @filter.command("md帮助")
    async def markdown_help(self, event: AstrMessageEvent):
        yield event.plain_result(
            "Markdown 文档插件\n\n"
            "/生成md 要求：调用模型生成并发送 Markdown\n"
            "/保存md 正文：直接保存并发送 Markdown\n"
            "/读取md 文件名：读取指定文档\n"
            "/读取md 最新：读取最近生成的文档\n"
            "/md列表：列出已有 Markdown 文档\n\n"
            "正常聊天也可说：\n"
            "“读取刚才生成的 md 并总结”\n"
            "“列出已有 Markdown 文档”\n"
            "“把上一个文档继续扩写后发给我”"
        )
