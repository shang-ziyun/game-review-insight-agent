"""生成评价洞察场景的样例数据集（可复现：固定随机种子）。

为什么要自己造数据：
1. TapTap 的真实评论属于平台与用户，抓取后开源会有版权与合规问题；
2. 评测需要"已知答案"，样例数据可以刻意设计出确定的问题分布，
   这样工具输出与预期结论能对得上，指标才有意义。

数据是虚构的，但结构照着真实评价来：评分 10 分制、版本号、时间、点赞数、正文。
"""
import json
import pathlib
import random

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "reviews.json"
GAMES_OUT = ROOT / "data" / "games.json"

# ---------- 方面词典：归因靠这张表，规则实现，不涉及模型 ----------
ASPECTS = {
    "性能": {
        "keys": ["卡顿", "掉帧", "发烫", "闪退", "加载", "优化", "耗电", "帧率", "发热", "卡死"],
        "good": [
            "这次优化是真的下了功夫，中端机也能稳 60 帧",
            "加载速度快了不少，切图基本无感",
            "发热控制比我预期好，连续打两小时也就温热",
        ],
        "bad": [
            "新地图一进去就掉帧，845 的机器也扛不住，这优化是真不行",
            "更新完发烫明显，玩二十分钟边框烫手，帧率还往下掉",
            "加载条能卡十秒，切个图要等半天，体验稀碎",
            "闪退三次了，每次都是进副本的时候，没法玩",
            "耗电快得离谱，一小时掉 40%，优化团队在干什么",
        ],
        "mid": [
            "性能一般般，能跑但不算流畅，希望后续再优化一下",
            "中画质还行，高画质就有点吃力了",
        ],
    },
    "付费": {
        "keys": ["氪金", "648", "抽卡", "逼氪", "礼包", "月卡", "价格", "付费", "内购", "战令", "首充"],
        "good": [
            "月卡党体验挺好，不充钱也能推完主线，这点难得",
            "定价算克制，礼包不算塞脸，好评",
            "纯粹想支持一下，买断感很轻，没有那种被追着要钱的感觉",
        ],
        "bad": [
            "礼包越来越贵了，一个月卡党直接被劝退，吃相难看",
            "新战令塞了一堆没用的材料还卖 68，谁给它的勇气",
            "抽卡概率写得很模糊，抽了 80 抽才出一个，这不明摆着割韭菜",
            "到处都是充值弹窗，点一下弹一次，玩得心烦",
            "以前不氪也能玩，现在核心玩法全锁在付费后面了",
        ],
        "mid": [
            "付费点有点多，但不算强制，看个人接受度",
            "价格偏贵，等打折再考虑",
        ],
    },
    "数值平衡": {
        "keys": ["数值", "强度", "削弱", "加强", "膨胀", "平衡", "倍率", "伤害", "超模", "砍"],
        "good": [
            "这轮平衡做得不错，几个冷门角色终于能上场了",
            "削弱幅度可以接受，没有一刀砍废，改得挺克制",
            "数值没有明显膨胀，老角色还能打，这点让人放心",
        ],
        "bad": [
            "把我练了半年的角色一刀砍废，补偿一句不提，心态崩了",
            "数值膨胀太严重，新角色伤害是旧角色两倍，前面的投入全白给",
            "削弱公告写得很敷衍，具体砍多少也不说，纯靠玩家自己测",
            "平衡组是不是不玩游戏，这个倍率明显有问题",
        ],
        "mid": [
            "数值有调整，体感差别不大，还要再打几天看看",
            "强度有点微妙，说不上强也说不上弱",
        ],
    },
    "剧情文案": {
        "keys": ["剧情", "文案", "叙事", "人物", "台词", "支线", "结局", "配音", "演出"],
        "good": [
            "剧情这块我是服气的，第三章那个反转完全没想到",
            "文案水平在线，支线里那些小人物的故事写得比主线还动人",
            "演出进步很大，几个关键场景的镜头语言有电影感",
            "人物立得住，不是那种工具人，会让人想了解他们的过去",
        ],
        "bad": [
            "剧情越写越飘，第二章之后完全是流水账，看不下去",
            "文案像翻译腔，台词念出来很出戏",
            "主线结局烂尾，前面铺了那么多伏笔一个都没收",
        ],
        "mid": [
            "剧情中规中矩，能看但不出彩",
            "前几章还行，后面有点拖沓",
        ],
    },
    "玩法手感": {
        "keys": ["玩法", "手感", "战斗", "操作", "难度", "内容量", "重复", "耐玩", "关卡", "机制"],
        "good": [
            "操作手感很扎实，反馈给得及时，节奏卡得舒服",
            "玩法有新意，那套环境互动做起来比想象的深",
            "内容量给得实在，玩了一百小时还没见底",
            "关卡设计有想法，同一张图能玩出好几种解法",
        ],
        "bad": [
            "玩法重复度太高，就是不断刷同样的副本，第三天就腻了",
            "手感偏黏，操作延迟明显，这类游戏做成这样很致命",
            "难度曲线断层，前一关随便过，后一关难得莫名其妙",
        ],
        "mid": [
            "玩法还是那套，没什么惊喜但也不难受",
            "手感需要适应，习惯之后还行",
        ],
    },
    "BUG稳定性": {
        "keys": ["bug", "报错", "黑屏", "掉线", "修复", "崩溃", "无法登录", "进不去"],
        "good": [
            "这次更新修了不少老问题，之前卡死的那个任务终于能过了",
            "掉线问题明显好转，打了两天没断过",
            "报错少了很多，稳定性算是跟上了",
        ],
        "bad": [
            "主线任务卡死，重进也没用，卡在这三天了，客服只会让我清缓存",
            "一进竞技场就黑屏，报错代码 E1027，官方论坛一堆人中招没人管",
            "掉线掉得离谱，一局能断三次，排位直接掉段",
            "更新后直接无法登录，卸载重装也没用，这也能上线？",
        ],
        "mid": [
            "偶尔报错，重启一下能好，不算致命",
            "还有点小 bug，但没到影响体验的程度",
        ],
    },
    "运营客服": {
        "keys": ["客服", "运营", "活动", "补偿", "公告", "回应", "官方", "态度", "社区"],
        "good": [
            "官方回应很快，问题反馈当天就有回复，态度是真好",
            "补偿给得大方，出问题直接发十连，这波处理得体面",
            "运营会听玩家意见，上次提的改动真的做了",
        ],
        "bad": [
            "运营装死，出这么大事一句公告都没有，玩家在社区吵翻天也没人理",
            "客服只会复制粘贴话术，问什么都没用",
            "补偿就给点破烂材料，把玩家当要饭的打发",
        ],
        "mid": [
            "运营态度还行，就是动作慢",
            "活动有点敷衍，但也没到不能接受",
        ],
    },
    "美术音乐": {
        "keys": ["画面", "美术", "立绘", "建模", "音乐", "音效", "配音", "场景", "风格"],
        "good": [
            "美术是真的强，那张主城全景我能站着看五分钟",
            "音乐做得用心，主题曲循环了很多遍",
            "立绘质量统一，没有那种明显的凑数稿",
        ],
        "bad": [
            "新皮肤建模崩得厉害，跟立绘完全两个人",
            "场景重复利用太严重，换个色调就当新地图卖",
            "音效廉价，打击音像在拍塑料",
        ],
        "mid": [
            "画面中上，风格我喜欢但细节一般",
            "音乐还可以，不算难听",
        ],
    },
}

# ---------- 版本画像：刻意做出版本间的差异，供版本对比工具使用 ----------
# pos/mid/neg: 好评(>=7) / 中评(5-6.9) / 差评(<=4) 的占比，决定均分与差评率
# bias: 各方面出问题的概率倍数（>1 更容易被吐槽，<1 更可能被夸）
PROFILES = [
    {
        "game": "归墟",
        "genre": "开放世界动作RPG",
        "version": "1.2",
        "date_range": ("2026-06-05", "2026-08-20"),
        "pos": 70, "mid": 22, "neg": 8,
        "bias": {"玩法手感": 0.5, "剧情文案": 0.5, "美术音乐": 0.6, "性能": 1.5},
        "note": "秋季版本，玩法与剧情口碑好",
    },
    {
        "game": "归墟",
        "genre": "开放世界动作RPG",
        "version": "1.3",
        "date_range": ("2026-09-10", "2026-11-25"),
        "pos": 30, "mid": 28, "neg": 42,
        "bias": {"性能": 3.2, "数值平衡": 2.8, "BUG稳定性": 1.8, "玩法手感": 0.7},
        "note": "新地图「沉钟海」上线，性能与削弱引争议",
    },
    {
        "game": "星海清扫队",
        "genre": "模拟经营",
        "version": "2.0",
        "date_range": ("2026-05-12", "2026-07-30"),
        "pos": 78, "mid": 18, "neg": 4,
        "bias": {"玩法手感": 0.5, "美术音乐": 0.6, "付费": 1.0},
        "note": "二周年大版本，内容量与手感受好评",
    },
    {
        "game": "星海清扫队",
        "genre": "模拟经营",
        "version": "2.1",
        "date_range": ("2026-08-15", "2026-11-20"),
        "pos": 22, "mid": 26, "neg": 52,
        "bias": {"付费": 3.6, "运营客服": 2.0, "数值平衡": 1.4},
        "note": "新增战令与礼包，付费争议集中爆发",
    },
    {
        "game": "长夜将至",
        "genre": "回合制策略",
        "version": "1.0",
        "date_range": ("2026-04-08", "2026-06-25"),
        "pos": 38, "mid": 30, "neg": 32,
        "bias": {"BUG稳定性": 3.4, "性能": 1.8, "剧情文案": 0.5},
        "note": "首发版本，剧情与美术好，稳定性差",
    },
    {
        "game": "长夜将至",
        "genre": "回合制策略",
        "version": "1.1",
        "date_range": ("2026-07-10", "2026-11-15"),
        "pos": 66, "mid": 27, "neg": 7,
        "bias": {"BUG稳定性": 0.6, "性能": 0.8, "剧情文案": 0.5, "玩法手感": 0.6},
        "note": "修复补丁，稳定性明显好转",
    },
]

OPENERS_GOOD = ["玩了快一个月了，说点真实感受：", "肝到现在，给个客观评价：", "本来没抱期待，结果：", "朋友安利的，进来就没出去：", ""]
OPENERS_BAD = ["忍了很久还是来吐个槽：", "说句不好听的：", "别被宣传骗了，实话实说：", "本来挺期待的，现在：", ""]
OPENERS_MID = ["先给个中间评价：", "玩了一周，感觉：", ""]
CLOSERS_GOOD = ["总体来说值得一试。", "这个版本我给高分。", "会继续玩下去。", ""]
CLOSERS_BAD = ["再这样真玩不下去了。", "建议观望，别急着重氪。", "希望官方能看到这条。", ""]
CLOSERS_MID = ["再看看后续更新吧。", "算不上神作，但也不烂。", ""]

USERS = [f"u{random.Random(7).randint(10000, 99999)}" for _ in range(1)]


def pick_score(rng: random.Random, profile) -> float:
    """真实平台的评分是 U 形（要么夸要么骂），不是正态。

    按版本设定的好评/中评/差评比例抽档，再在档内取分，
    这样差评率才接近真实平台，也才有足够语料做归因。
    """
    tier = rng.choices(
        ["good", "mid", "bad"],
        weights=[profile["pos"], profile["mid"], profile["neg"]],
    )[0]
    if tier == "good":
        return round(rng.uniform(7.0, 10.0), 1)
    if tier == "mid":
        return round(rng.uniform(5.0, 6.9), 1)
    return round(rng.uniform(1.0, 4.0), 1)


def build_one(rng, profile, aspects_for_review):
    score = pick_score(rng, profile)
    good = score >= 7
    bad = score <= 4

    parts = []
    pool = OPENERS_GOOD if good else (OPENERS_BAD if bad else OPENERS_MID)
    parts.append(rng.choice(pool))

    for aspect in aspects_for_review:
        a = ASPECTS[aspect]
        if good:
            parts.append(rng.choice(a["good"]))
        elif bad:
            parts.append(rng.choice(a["bad"]))
        else:
            parts.append(rng.choice(a["mid"] if rng.random() < 0.6 else a["bad" if rng.random() < 0.5 else "good"]))

    pool = CLOSERS_GOOD if good else (CLOSERS_BAD if bad else CLOSERS_MID)
    parts.append(rng.choice(pool))

    # 拼句时补句读：真人不会把"...60 帧"和"这个版本我给高分"粘在一起
    out = []
    for p in parts:
        p = (p or "").strip()
        if not p:
            continue
        if not p.endswith(("。", "！", "？", "…", "：", "，", "、")):
            p += "。"
        out.append(p)
    text = "".join(out)
    return score, text


def main():
    rng = random.Random(20261201)
    reviews = []
    rid = 0
    for profile in PROFILES:
        # 每个版本 60 条
        for _ in range(60):
            rid += 1
            # 先决定这条评论聊几个方面（1-3 个）。
            # 差评优先谈该版本的病灶，好评优先谈没出问题的部分——
            # 这样归因结果才有区分度，否则各方面好坏混杂，看不出问题在哪。
            n = rng.choices([1, 2, 3], weights=[0.35, 0.45, 0.20])[0]
            names = list(ASPECTS.keys())
            is_neg = rng.random() < profile["neg"]
            if is_neg:
                weights = [profile["bias"].get(a, 1.0) for a in names]
            else:
                weights = [max(0.35, 1.0 / profile["bias"].get(a, 1.0)) for a in names]
            chosen = []
            for _ in range(n):
                a = rng.choices(names, weights=weights)[0]
                if a not in chosen:
                    chosen.append(a)

            score, text = build_one(rng, profile, chosen)
            y1, m1, d1 = map(int, profile["date_range"][0].split("-"))
            y2, m2, d2 = map(int, profile["date_range"][1].split("-"))
            start = d1 + (m1 - 1) * 31 + (y1 - 2026) * 372
            end = d2 + (m2 - 1) * 31 + (y2 - 2026) * 372
            day = rng.randint(start, end)
            y = 2026 + day // 372
            m = (day % 372) // 31 + 1
            d = day % 31 + 1
            m = min(m, 12)
            d = min(d, 28)

            reviews.append(
                {
                    "id": f"r{rid:04d}",
                    "game": profile["game"],
                    "version": profile["version"],
                    "user": f"u{rng.randint(100000, 999999)}",
                    "score": score,
                    "likes": int(abs(rng.gauss(0, 1)) * 60) + (rng.randint(20, 240) if score <= 3 else rng.randint(0, 40)),
                    "date": f"{y}-{m:02d}-{d:02d}",
                    "text": text,
                }
            )

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(reviews, ensure_ascii=False, indent=1), encoding="utf-8")

    games = [
        {"name": p["game"], "genre": p["genre"], "version": p["version"], "note": p["note"]}
        for p in PROFILES
    ]
    # 同一游戏多版本合并成一条，versions 列出全部版本
    merged = {}
    for g in games:
        key = g["name"]
        if key in merged:
            merged[key]["versions"].append(g["version"])
        else:
            merged[key] = {
                "name": key,
                "genre": g["genre"],
                "versions": [g["version"]],
                "note": g["note"],
            }
    GAMES_OUT.write_text(json.dumps(list(merged.values()), ensure_ascii=False, indent=1), encoding="utf-8")

    # 打印分布，确认设计意图达成
    from collections import Counter

    print(f"共 {len(reviews)} 条评论")
    for p in PROFILES:
        rows = [r for r in reviews if r["game"] == p["game"] and r["version"] == p["version"]]
        avg = sum(r["score"] for r in rows) / len(rows)
        neg = sum(1 for r in rows if r["score"] <= 4) / len(rows)
        print(f"  {p['game']} v{p['version']}: 均分 {avg:.2f}  差评率 {neg:.0%}  ({len(rows)} 条)")


if __name__ == "__main__":
    main()
