"""Weakly supervised platform-topic classifier for Chinese TapTap App reviews."""
import json
import math
import re
import zlib
from functools import lru_cache
from pathlib import Path

LOCAL = Path(__file__).resolve().parents[1] / "data" / "local-taptap"
MODEL = LOCAL / "topics.json"
SEEDS = {
    "推荐与搜索": ("推荐", "搜索", "找游戏", "排行榜"),
    "下载与安装": ("下载", "安装", "更新不了"),
    "社区与内容": ("社区", "论坛", "帖子", "发帖", "评论区"),
    "账号与登录": ("账号", "帐号", "登录", "登陆", "验证码", "实名"),
    "广告与会员": ("广告", "会员", "自动续费"),
    "界面与操作": ("界面", "页面", "按钮", "排版", "布局"),
    "性能与稳定性": ("卡顿", "闪退", "崩溃", "黑屏", "加载"),
    "客服与反馈": ("客服", "申诉", "投诉", "反馈"),
}

def features(text):
    text = re.sub(r"\s+", "", text.lower())
    return {zlib.crc32(text[i:i+2].encode()) % 8192 for i in range(len(text)-1)}

def labels(text):
    return [name for name, words in SEEDS.items() if any(w in text for w in words)]

@lru_cache(maxsize=1)
def load_model():
    return json.loads(MODEL.read_text(encoding="utf8")) if MODEL.exists() else {}

def classify(text):
    model = load_model()
    x = features(text)
    return [name for name, (bias, weights) in model.items()
            if bias + sum(weights.get(str(k), 0) for k in x) >= 0]

