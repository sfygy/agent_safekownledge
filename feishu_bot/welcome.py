"""Static Feishu help card and per-application daily welcome state."""

import json
import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5


MENU_KEY = "lng_help"


def help_card(real_qa: bool) -> str:
    intro = (
        "直接发送问题，我可以帮你查找 LNG 安全制度、操作规程、隐患排查要求和应急处置依据。"
        "有引用时，请对照原文核实。"
        if real_qa else "当前为演示模式，未开启真实知识库问答。"
    )
    card = {
        "header": {
            "template": "blue",
            "title": {"tag": "plain_text", "content": "LNG 安全知识问答助手"},
        },
        "elements": [
            {"tag": "markdown", "content": intro},
            {"tag": "markdown", "content": (
                "**试试这样问**\n"
                "• LNG 储罐日常检查有哪些要求？\n"
                "• 设备泄漏时应查阅哪些应急处置规定？\n"
                "• 动火作业前需要满足哪些条件？"
            )},
            {"tag": "hr"},
            {"tag": "markdown", "content": (
                "发送 **帮助** 可再次查看。请仅使用获准的测试数据。\n"
                "回答仅供参考，现场操作以现行制度和应急预案为准。"
            )},
        ],
    }
    return json.dumps(card, ensure_ascii=False)


class Welcome:
    def __init__(self, app_id: str, owner: str, directory: Path, send):
        self.key = str(uuid5(NAMESPACE_URL, f"lng-welcome/{app_id}/{owner}"))
        self.directory = directory
        self.send = send

    def daily(self):
        self.directory.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.directory / "welcome.sqlite3")) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS welcome (account TEXT PRIMARY KEY, day TEXT)")
            # Serialize competing instances. Only commit after Feishu acknowledges delivery.
            db.execute("BEGIN IMMEDIATE")
            today = date.today().isoformat()
            row = db.execute("SELECT day FROM welcome WHERE account = ?", (self.key,)).fetchone()
            if row and row[0] == today:
                return
            self.send(f"{self.key}/{today}")
            db.execute("INSERT OR REPLACE INTO welcome VALUES (?, ?)", (self.key, today))
