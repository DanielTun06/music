"""Guess a song's mood from how it sounds, its genre and its lyrics.

Spotify no longer gives apps like this one its own mood data, so this uses:
  * the sound of a 30-second preview: energy, beat and key (see sound.py),
  * the genre, from Apple's free iTunes search (no key needed), and
  * how many lyric lines contain love / sad / happy / hype words.

It's a guess. A mood picked by hand in the popup (M key) is remembered per song
and always wins over the guess.
"""

import json
import os
import re

import requests

import sound as song_sound

MOODS = ["romantic", "chaotic", "moody", "hype", "happy", "calm"]

_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".song_moods.json")

# Entries are matched at the start of a word ("kiss" also finds "kisses");
# a trailing $ means the whole word only.
_WORDS = {
    "romantic": """
        love$ loves$ loved$ lover loving$ darling sweetheart honey$ kiss hug$ heart$ hearts$ beloved marry
        valentine romance forever$ beautiful$ gorgeous amazing$ perfect$ adore cuddl embrace soulmate
        liebe$ lieb$ verliebt küss herz$ schatz$ umarm
        liefde hou$ lief$ liefste kus$ kussen hart$ verliefd schat$
        люб поцел сердц нежн милая$ милый$ обним
    """,
    "moody": """
        cry$ cries$ cried$ crying$ tear$ tears$ lonely loneliness alone$ goodbye hurt pain sad$ sadness sorrow
        broken$ heartbreak miss$ missing$ regret gone$ lost$ empty$ sorry$ grief forget$ numb$ drown die$ dying$
        misery bleed ache fade$ cold$ ghost$ leaving$ without$
        weine weint träne allein einsam schmerz traurig vermiss verloren abschied
        huil traan tranen eenzaam pijn$ verdriet mis$ gemist verloren vaarwel
        плач слез слёз одинок боль$ боли$ груст печал прощай тоск скуча
    """,
    "happy": """
        happy happiness smile smiling sunshine dance$ dancing$ party celebrate fun$ laugh joy$ summer$
        holiday clap$ sunny yay$ hooray
        glücklich lache tanz sonne$ sommer feier freude
        blij gelukkig lach dans$ dansen zon$ zomer feest
        счаст улыб танц солнц праздник весел
    """,
    "hype": """
        money$ cash$ bitch nigga fuck gang$ hustle boss$ king$ haters rich$ flex homie humble$ ballin
        fight$ fighter win$ winner champion power$ fire$ warrior unstoppable
        geld$ bruder$ digga kampf деньг брат$ сила$
    """,
}

# Scripts written without spaces between words: plain "is it in the line" matching
_PIECES = {
    "romantic": ["ချစ်", "နှလုံးသား", "အနမ်း", "ရင်ခွင်", "사랑", "키스", "愛", "爱", "恋", "キス", "抱きしめ"],
    "moody": ["လွမ်း", "မျက်ရည်", "ငိုကြွေး", "ငိုနေ", "နာကျင်", "အထီးကျန်", "ဝမ်းနည်း", "ခွဲခွာ", "ကြေကွဲ", "လမ်းခွဲ",
              "အသည်းကွဲ", "눈물", "이별", "외로", "슬픈", "그리워", "涙", "泣", "悲", "寂", "孤独"],
    "happy": ["good time", "ပျော်", "ကခုန်", "행복", "웃", "춤", "幸せ", "笑", "踊"],
    "hype": [],
}

# Chinese, simplified and traditional
_CHINESE = {
    "romantic": """
        喜欢 喜歡 心动 心動 拥抱 擁抱 牵手 牽手 牵着 牽著 牽着 亲吻 親吻 吻 告白 表白 嫁 娶 浪漫 温柔 溫柔 甜 戀
        一辈子 一輩子 陪你 陪着你 陪著你 陪伴 遇见你 遇見你 宝贝 寶貝 亲爱 親愛 情人 守护 守護 抱紧 抱緊 在一起 余生 餘生
    """,
 "moody": """
        泪 淚 哭 心碎 破碎 寂寞 孤单 孤單 孤獨 难过 難過 伤 傷 痛 分手 离别 離別 再见 再見 失去 后悔 後悔 遗憾 遺憾
        可惜 回忆 回憶 忘记 忘記 忘了 忘掉 放手 放弃 放棄 错过 錯過 对不起 對不起
        抱歉 来不及 來不及 没能 沒能 没了你 沒了你 没有你 沒有你 散场 散場 散了 坠落 墜落 沉重 不爱 不愛 背叛
        谎言 謊言 虚伪 虛偽 空虚 空虛 舍不得 捨不得 凋谢 凋謝 绝望 絕望 心酸 委屈
    """,
    "happy": """
        快乐 快樂 开心 開心 跳舞 起舞 阳光 陽光 太阳 太陽 派对 派對 幸福 唱歌 歌唱 飞翔 飛翔 夏天 欢乐 歡樂 欢呼 歡呼
    """,
    "hype": "兄弟 江湖 战斗 戰鬥 热血 熱血 称王 稱王 王者 赚钱 賺錢 燃烧 燃燒 无敌 無敵 嚣张 囂張",
}
for _mood, _words in _CHINESE.items():
    _PIECES[_mood] += _words.split()

# (genre contains..., mood, how strongly)
_GENRES = [
    (("techno", "trance", "dance", "electronic", "house", "dubstep", "hardcore", "hardstyle", "jungle", "drum",
      "industrial", "metal", "punk", "rave", "breakbeat"), "chaotic", 0.40),
    (("rap", "hip-hop", "hip hop", "hardrock", "hard rock"), "hype", 0.30),
    (("rock",), "hype", 0.18),
    (("r&b", "soul"), "romantic", 0.06),
    (("blues",), "moody", 0.12),
    (("disco", "reggae", "latin", "children"), "happy", 0.12),
    (("classical", "ambient", "new age", "jazz", "instrumental"), "calm", 0.12),
]

# Sad songs are full of the word "love" too, so a sad line counts for more
_WEIGHT = {"romantic": 1.0, "moody": 1.6, "happy": 1.2, "hype": 1.0}
_MIN_SCORE = 0.09
# Lyrics alone can't outvote a clear genre: techno stays chaotic whatever its few words say
_MAX_WORD_SCORE = 0.35
_FEW_LINES = 12  # songs with fewer lines than this get proportionally less say from their words

RAP_SPEED = 3.9  # syllables per second
# How much a (soft, energetic) sound adds to or takes from each mood
_SOUND = {
    "moody": (0.14, -0.22),
    "romantic": (0.06, -0.12),
    "calm": (0.10, 0.02),
    "happy": (-0.10, 0.20),
    "hype": (-0.05, 0.06),
    "chaotic": (-0.10, 0.04),
}


def _compile(words):
    parts = [re.escape(w[:-1]) + r"\b" if w.endswith("$") else re.escape(w) for w in words.split()]
    return re.compile(r"\b(?:" + "|".join(parts) + ")", re.IGNORECASE)


_PATTERNS = {mood: _compile(words) for mood, words in _WORDS.items()}


def _hits(mood, line):
    return bool(_PATTERNS[mood].search(line)) or any(p in line for p in _PIECES[mood])


def _plain(text):
    """'Happy (From "X") - Remastered' -> 'happy', for comparing titles."""
    text = re.split(r"\s[-–]\s|[(\[]", text)[0]
    return re.sub(r"\W+", " ", text).strip().lower()


def fetch_genre(title, artist):
    """The song's genre according to iTunes, or '' if it isn't found."""
    main_artist = artist.split(",")[0].strip()
    try:
        resp = requests.get(
            "https://itunes.apple.com/search",
            params={"term": f"{_plain(title) or title} {main_artist}", "entity": "song", "limit": 5},
            timeout=6,
        )
        resp.raise_for_status()
        results = resp.json().get("results", [])
    except Exception:
        return ""

    want_artist, want_title = _plain(main_artist), _plain(title)
    for check in (
        lambda r: want_artist and want_artist in _plain(r.get("artistName", "")),
        lambda r: _plain(r.get("trackName", "")) == want_title,  # artist spelled in another alphabet
    ):
        for r in results:
            if check(r):
                return r.get("primaryGenreName", "")
    return ""


def singing_speed(lyric_lines):
    """Syllables per second in a typical line: around 2-3 when sung, 5+ when rapped."""
    speeds = []
    for (start, text), (end, _) in zip(lyric_lines or [], (lyric_lines or [])[1:]):
        # one Chinese/Japanese/Korean character is a syllable; a written word is about 1.4
        characters = len(re.findall("[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7a3]", text))
        words = len(re.findall(r"[^\W\d_\u3040-\u30ff\u3400-\u9fff\uac00-\ud7a3\u1000-\u109f]+", text))
        syllables = characters + 1.4 * words
        if syllables >= 4 and 0.4 < end - start < 8:
            speeds.append(syllables / (end - start))
    return sorted(speeds)[len(speeds) // 2] if len(speeds) >= 8 else 0.0


def energy_of(sound):
    """0 = soft ballad, 1 = club track, from the numbers sound.measure() gives."""
    energy = 0.8 * (sound["attack"] - 0.05) / 0.10 + 0.2 * (sound["beat"] - 0.2) / 0.5
    return max(0.0, min(1.0, energy))


def score_moods(title, lyric_lines, genre, sound=None):
    scores = dict.fromkeys(MOODS, 0.0)

    # Each different line counts once, so a repeated chorus can't decide everything
    lines = {text.strip().lower() for _, text in lyric_lines or [] if text.strip()}
    for mood, weight in _WEIGHT.items():
        if lines:
            share = sum(_hits(mood, line) for line in lines) / max(len(lines), _FEW_LINES)
            scores[mood] += min(_MAX_WORD_SCORE, weight * share)
        if _hits(mood, title.lower()):
            scores[mood] = min(_MAX_WORD_SCORE, scores[mood] + 0.10)

    genre = genre.lower()
    for names, mood, bonus in _GENRES:
        if any(name in genre for name in names):
            scores[mood] += bonus
            break

    # Rapped rather than sung
    scores["hype"] += max(0.0, min(0.30, (singing_speed(lyric_lines) - RAP_SPEED) * 0.2))

    # The sound decides how much to believe the words: a sad line over a party
    # beat isn't a sad song, and the same line over a quiet piano is
    if sound:
        energy = energy_of(sound)
        for mood, (soft, loud) in _SOUND.items():
            scores[mood] += soft + (loud - soft) * energy
        scores["happy"] += max(-0.06, min(0.06, sound["major"] * 0.2))
        # A hard, steady club beat with hardly any words
        if energy > 0.75 and sound["beat"] > 0.6 and len(lines) < _FEW_LINES:
            scores["chaotic"] += 0.25
    return scores


def look_up(title, artist, isrc):
    """The slow, online half: (genre, sound numbers or None). Doesn't need the lyrics,
    so it can run while they're still being fetched."""
    samples = song_sound.fetch_preview(isrc)
    return fetch_genre(title, artist), song_sound.measure(samples) if samples is not None else None


def detect_mood(title, lyric_lines, genre, sound):
    """(mood, energy 0..1) for a song; energy is 0.5 when its sound isn't available."""
    scores = score_moods(title, lyric_lines, genre, sound)
    best = max(scores, key=scores.get)
    return best if scores[best] >= _MIN_SCORE else "calm", energy_of(sound) if sound else 0.5


def _load_saved():
    try:
        with open(_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def get_saved_mood(track_id):
    mood = _load_saved().get(track_id)
    return mood if mood in MOODS else None


def save_mood(track_id, mood):
    """Remember a hand-picked mood for this song; None goes back to guessing."""
    saved = _load_saved()
    if mood is None:
        saved.pop(track_id, None)
    else:
        saved[track_id] = mood
    try:
        with open(_FILE, "w", encoding="utf-8") as f:
            json.dump(saved, f)
    except OSError:
        pass
