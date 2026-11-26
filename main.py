"""
NEON RIFT  -  аркадный шутер на Python + pygame
=================================================
* 3 персонажа (NOVA, BULWARK, SPECTRE) с уникальным оружием и способностью
* 50 секторов, мини-боссы на 10/20/30/40, главный босс THE OVERMIND на 50
* 10 видов врагов, 10 улучшений, монетки и магазин каждые 5 уровней
* 10 достижений (сохраняются в файл neon_rift_save.json) + меню достижений
* Мобильное управление: плавающий джойстик слева, кнопка способности справа,
  авто-прицеливание. Работает и на ПК (WASD/стрелки + ПРОБЕЛ).
* Без внешних файлов: вся графика рисуется кодом.

Запуск:   pip install pygame   ->   python neon_rift.py
Телефон:  Android - Pydroid 3 (pip -> pygame); в браузере - через pygbag.
"""
import asyncio
import json
import math
import os
import random
import textwrap

import pygame
from pygame import Vector2 as V

pygame.init()
W, H = 960, 540
FPS = 60
ARENA = pygame.Rect(16, 16, W - 32, H - 32)
ABILITY_POS = (W - 95, H - 95)
ABILITY_HIT = 105   # радиус нажатия кнопки способности (больше, чем рисунок)
ABILITY_BUFFER = 0.4  # сек: нажатие "запоминается", если способность ещё не готова
PAUSE_POS = (W - 38, 38)
PAUSE_HIT = 64   # радиус нажатия кнопки паузы (рисунок меньше)

ANDROID = "ANDROID_ARGUMENT" in os.environ or "ANDROID_PRIVATE" in os.environ
screen = pygame.display.set_mode((W, H), pygame.SCALED | (pygame.FULLSCREEN if ANDROID else pygame.RESIZABLE))
pygame.display.set_caption("NEON RIFT")


# ----------------------------------------------------------------- helpers
def clamp(v, a, b):
    return a if v < a else b if v > b else v


def mul(c, k):
    return tuple(max(0, min(255, int(v * k))) for v in c)


def lerp_col(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


# --- шрифт с поддержкой кириллицы (иначе - транслит, чтобы не было квадратиков)
FONT_PATH = None
HAS_CYR = False


def _init_fonts():
    global FONT_PATH, HAS_CYR
    names = [None, "dejavusans", "arial", "liberationsans", "notosans", "roboto",
             "droidsans", "freesans", "verdana", "tahoma", "segoeui"]
    for n in names:
        path = None if n is None else pygame.font.match_font(n)
        if n is not None and not path:
            continue
        try:
            m = pygame.font.Font(path, 24).metrics("Яжёщ")
            if m and all(x is not None for x in m):
                FONT_PATH, HAS_CYR = path, True
                return
        except Exception:
            continue


_init_fonts()

_TR = dict(zip("абвгдежзийклмнопрстуфхцчшщъыьэюя",
               ["a", "b", "v", "g", "d", "e", "zh", "z", "i", "y", "k", "l", "m", "n", "o", "p", "r", "s", "t",
                "u", "f", "kh", "ts", "ch", "sh", "shch", "", "y", "", "e", "yu", "ya"]))
_TR["ё"] = "yo"


def tr(s):
    out = []
    for ch in s:
        low = ch.lower()
        if low in _TR:
            t = _TR[low]
            out.append(t.capitalize() if ch != low else t)
        else:
            out.append(ch)
    return "".join(out)


_fonts = {}


def font(size):
    size = int(size)
    f = _fonts.get(size)
    if f is None:
        f = _fonts[size] = pygame.font.Font(FONT_PATH, size)
    return f


def text(surf, s, size, pos, color=(255, 255, 255), anchor="center", shadow=True, maxw=None):
    if not HAS_CYR:
        s = tr(s)
    size = int(size)
    f = font(size)
    if maxw:
        while f.size(s)[0] > maxw and size > 12:
            size -= 1
            f = font(size)
    img = f.render(s, True, color)
    r = img.get_rect()
    setattr(r, anchor, (int(pos[0]), int(pos[1])))
    if shadow:
        surf.blit(f.render(s, True, (0, 0, 0)), r.move(2, 2))
    surf.blit(img, r)
    return r


_glow = {}


def glow(surf, pos, r, color):
    r = int(r)
    key = (r, color)
    s = _glow.get(key)
    if s is None:
        s = pygame.Surface((r * 2, r * 2))
        s.fill((0, 0, 0))
        for i in range(r, 0, -2):
            f = (1 - i / r) ** 2 * 0.9
            pygame.draw.circle(s, mul(color, f), (r, r), i)
        _glow[key] = s
    surf.blit(s, (pos[0] - r, pos[1] - r), special_flags=pygame.BLEND_ADD)


def rot_poly(pts, pos, ang, scale=1.0):
    c, s = math.cos(ang), math.sin(ang)
    return [(pos[0] + (x * c - y * s) * scale, pos[1] + (x * s + y * c) * scale) for x, y in pts]


def ngon(n, rot=0.0):
    return [(math.cos(rot + i * math.tau / n), math.sin(rot + i * math.tau / n)) for i in range(n)]


def seg_dist(p, a, b):
    ab = b - a
    l2 = ab.length_squared()
    if l2 == 0:
        return (p - a).length()
    t = clamp((p - a).dot(ab) / l2, 0, 1)
    return (p - (a + ab * t)).length()


def safe_norm(v, default=None):
    if v.length_squared() < 1e-9:
        return default if default is not None else V(0, 1)
    return v.normalize()


# ------------------------------------------------------------------- save
try:
    if ANDROID:   # на Android писать можно только в приватную папку приложения
        _base = os.environ.get("ANDROID_PRIVATE") or os.environ.get("ANDROID_ARGUMENT") or "."
    else:
        _base = os.path.dirname(os.path.abspath(__file__))
    SAVE_PATH = os.path.join(_base, "neon_rift_save.json")
except NameError:
    SAVE_PATH = "neon_rift_save.json"


def load_save():
    d = {"ach": {}, "deaths": 0, "kills": 0, "bests": {}, "diff": 1}
    try:
        with open(SAVE_PATH, encoding="utf-8") as f:
            d.update(json.load(f))
    except Exception:
        pass
    return d


def write_save(d):
    try:
        with open(SAVE_PATH, "w", encoding="utf-8") as f:
            json.dump(d, f)
    except Exception:
        pass


# ------------------------------------------------------------------- data
ACHIEVEMENTS = [
    ("first_blood", "Первая кровь", "Убейте первого врага"),
    ("time_flies", "Время летит", "Пройдите 3 уровень"),
    ("still_alive", "Ещё живой", "Выживите с 10-30 HP и вылечитесь аптечкой"),
    ("maybe_better", "Может оно и к лучшему?", "Умрите 10 раз"),
    ("rustle", "Я слышал шорох", "Убейте более 100 врагов"),
    ("stronger", "Я чувствую себя сильнее", "Выберите улучшение между уровнями"),
    ("who_i_see", "Кого я вижу", "Доберитесь до босса"),
    ("sweat", "Ладно тут я попотел", "Победите босса"),
    ("bored", "Так этот мне наскучил, и этот, и этот...", "Выберите одного из персонажей"),
    ("came", "Я пришёл", "Начните игру"),
    ("diff_easy", "Прям как карапуз", "Пройдите игру на сложности Easy"),
    ("diff_normal", "Не надо аплодисментов, а их как раз и нету", "Пройдите игру на сложности Normal"),
    ("diff_hard", "Я здесь босс", "Пройдите игру на сложности Hard"),
    ("diff_very_hard", "Ну очень сложный блокбастер", "Пройдите игру на сложности Very Hard"),
    ("diff_impossible", "Я король этой игры", "Пройдите игру на сложности Impossible"),
]

# hp/spd/dmg - множители врагов, cd - множитель пауз между выстрелами (меньше = стреляют чаще),
# cnt - количество врагов, heal/coin - шанс аптечек и монеты, score - множитель очков
DIFFICULTIES = [
    dict(id="easy", name="EASY", color=(120, 255, 140), hp=0.7, spd=0.9, dmg=0.6, cd=1.3, cnt=0.8,
         heal=1.5, coin=1.2, score=0.5, ach="diff_easy"),
    dict(id="normal", name="NORMAL", color=(120, 200, 255), hp=1.0, spd=1.0, dmg=1.0, cd=1.0, cnt=1.0,
         heal=1.0, coin=1.0, score=1.0, ach="diff_normal"),
    dict(id="hard", name="HARD", color=(255, 200, 80), hp=1.3, spd=1.05, dmg=1.4, cd=0.9, cnt=1.1,
         heal=0.8, coin=1.0, score=1.5, ach="diff_hard"),
    dict(id="very_hard", name="VERY HARD", color=(255, 120, 70), hp=1.6, spd=1.1, dmg=1.8, cd=0.8, cnt=1.2,
         heal=0.6, coin=0.9, score=2.0, ach="diff_very_hard"),
    dict(id="impossible", name="IMPOSSIBLE", color=(255, 60, 90), hp=2.0, spd=1.2, dmg=2.4, cd=0.7, cnt=1.35,
         heal=0.4, coin=0.8, score=3.0, ach="diff_impossible"),
]
DIFF = DIFFICULTIES[1]

CHARS = [
    dict(name="NOVA", role="Balanced striker", color=(0, 230, 255), hp=100, speed=235, rate=0.17,
         dmg=1.0, acd=9.0, r=13, range=720, ability="PULSE",
         desc=["Rapid precise fire", "PULSE: shockwave that", "damages & clears bullets"],
         stats=(0.55, 0.78, 0.60, 1.0)),
    dict(name="BULWARK", role="Heavy tank", color=(255, 165, 50), hp=170, speed=175, rate=0.55,
         dmg=0.9, acd=12.0, r=18, range=270, ability="AEGIS",
         desc=["Close-range shotgun", "AEGIS: 3.5s shield that", "burns enemies on touch"],
         stats=(1.0, 0.55, 0.85, 0.35)),
    dict(name="SPECTRE", role="Fast assassin", color=(255, 70, 210), hp=75, speed=295, rate=0.09,
         dmg=0.8, acd=3.2, r=11, range=620, ability="BLINK",
         desc=["Piercing minigun", "BLINK: teleport dash that", "hurts everything on path"],
         stats=(0.35, 1.0, 0.80, 0.85)),
]

ENEMY = {
    "drone": dict(hp=2.0, speed=100, r=12, dmg=10, color=(255, 80, 110), score=10, coin=1.0),
    "gunner": dict(hp=5.0, speed=75, r=14, dmg=10, color=(255, 175, 60), score=25, coin=1.5),
    "dasher": dict(hp=4.0, speed=65, r=13, dmg=16, color=(190, 100, 255), score=30, coin=1.5),
    "brute": dict(hp=20.0, speed=55, r=23, dmg=25, color=(110, 220, 120), score=70, coin=4.0),
    "splitter": dict(hp=9.0, speed=72, r=17, dmg=12, color=(70, 200, 255), score=45, coin=2.0),
    "swarmer": dict(hp=1.2, speed=165, r=8, dmg=6, color=(170, 255, 60), score=6, coin=0.4),
    "sniper": dict(hp=5.0, speed=70, r=13, dmg=10, color=(225, 230, 255), score=50, coin=2.5),
    "exploder": dict(hp=5.0, speed=88, r=15, dmg=14, color=(255, 140, 40), score=40, coin=2.0),
    "healer": dict(hp=9.0, speed=75, r=15, dmg=8, color=(80, 255, 200), score=60, coin=3.0),
    "spinner": dict(hp=16.0, speed=60, r=18, dmg=12, color=(255, 230, 80), score=70, coin=3.0),
    # --- уровни 11-20
    "orbiter": dict(hp=7.0, speed=120, r=13, dmg=12, color=(255, 100, 180), score=55, coin=2.5),
    "layer": dict(hp=9.0, speed=85, r=15, dmg=12, color=(220, 220, 90), score=55, coin=2.5),
    "bouncer": dict(hp=8.0, speed=130, r=14, dmg=16, color=(90, 255, 230), score=50, coin=2.0),
    # --- уровни 21-30
    "mortar": dict(hp=10.0, speed=60, r=16, dmg=10, color=(255, 120, 90), score=70, coin=3.0),
    "teleporter": dict(hp=8.0, speed=70, r=13, dmg=12, color=(130, 150, 255), score=70, coin=3.0),
    "summoner": dict(hp=16.0, speed=60, r=18, dmg=10, color=(235, 120, 255), score=90, coin=4.0),
    # --- уровни 31-40
    "beamer": dict(hp=10.0, speed=70, r=15, dmg=20, color=(255, 60, 60), score=90, coin=3.5),
    "frost": dict(hp=9.0, speed=75, r=14, dmg=10, color=(150, 220, 255), score=80, coin=3.0),
    "buffer": dict(hp=14.0, speed=65, r=16, dmg=8, color=(230, 230, 60), score=90, coin=3.5),
    # --- уровни 41-50
    "ghost": dict(hp=12.0, speed=95, r=15, dmg=18, color=(210, 210, 255), score=100, coin=4.0),
    "gravitron": dict(hp=22.0, speed=55, r=20, dmg=12, color=(150, 80, 220), score=110, coin=4.5),
    "missile": dict(hp=12.0, speed=65, r=16, dmg=10, color=(255, 100, 60), score=100, coin=4.0),
    "boss": dict(hp=300.0, speed=0, r=50, dmg=25, color=(255, 50, 90), score=1000, coin=0),
}

# каждые 10 уровней добавляются 3 новых врага
NEW_ENEMIES = {
    11: ["ORBITER", "MINE LAYER", "BOUNCER"],
    21: ["MORTAR", "BLINKER", "SUMMONER"],
    31: ["BEAMER", "FROST", "BUFFER"],
    41: ["GHOST", "GRAVITRON", "MISSILER"],
}

BOSSES = {
    10: dict(name="GLITCH WARDEN", hp=260, color=(0, 230, 255), phases=2, r=40, sides=4),
    20: dict(name="SPORE QUEEN", hp=380, color=(140, 255, 90), phases=2, r=42, sides=5),
    30: dict(name="CRIMSON TYRANT", hp=520, color=(255, 90, 90), phases=3, r=46, sides=6),
    40: dict(name="FROST ENGINE", hp=680, color=(120, 200, 255), phases=3, r=48, sides=7),
    50: dict(name="THE OVERMIND", hp=900, color=(255, 50, 90), phases=3, r=50, sides=8),
}

WORLDS = ["Cyber Grid", "Toxic Foundry", "Crimson Core", "Frozen Static", "Void Citadel"]


def level_name(level):
    if level in BOSSES:
        return BOSSES[level]["name"]
    return "%s %d" % (WORLDS[min(4, (level - 1) // 10)], (level - 1) % 10 + 1)


THEMES = [  # (bg top, bg bottom, grid, accent)
    ((6, 10, 30), (10, 30, 56), (24, 60, 96), (0, 230, 255)),
    ((12, 24, 12), (26, 44, 18), (48, 90, 40), (140, 255, 90)),
    ((34, 8, 16), (56, 14, 20), (100, 30, 44), (255, 90, 90)),
    ((8, 20, 34), (18, 44, 66), (50, 100, 140), (140, 210, 255)),
    ((16, 4, 26), (6, 0, 12), (70, 20, 90), (255, 60, 220)),
]

UPGRADES = [
    ("DAMAGE", "+25% bullet damage", (255, 90, 90)),
    ("OVERCLOCK", "+20% fire rate", (255, 220, 80)),
    ("HULL", "+30 max HP and heal 30", (90, 255, 140)),
    ("THRUSTERS", "+10% move speed", (90, 200, 255)),
    ("QUICK CORE", "-20% ability cooldown", (200, 120, 255)),
    ("REPAIR", "Restore 60% HP", (120, 255, 200)),
    ("TOXIC", "Your bullets poison enemies for 5 seconds", (130, 255, 60)),
    ("ALL GOOD", "Shield that blocks all bullets for 10 seconds", (120, 255, 170)),
    ("UP", "3 medkits appear around you", (255, 120, 160)),
    ("OH HELLO", "A little buddy appears and shoots enemies", (255, 200, 120)),
]

STAT_COL = {
    "dmg": (255, 90, 90), "crit": (255, 160, 60), "crit_dmg": (255, 160, 60), "speed": (90, 200, 255),
    "firerate": (255, 220, 80), "maxhp_flat": (90, 255, 140), "cdr": (200, 120, 255), "acd_cost": (200, 120, 255),
    "armor": (170, 190, 220), "armor_bullet": (170, 190, 220), "pickup": (255, 230, 100),
    "pickup_speed": (255, 230, 100), "aim": (120, 255, 230), "area": (255, 130, 70), "pierce": (255, 130, 70),
    "double": (255, 220, 80), "dodge": (150, 255, 200), "block": (150, 255, 200), "boss_dmg": (255, 70, 110),
    "heal_eff": (120, 255, 170), "regen": (120, 255, 170), "combo_dur": (255, 200, 120),
    "knock_res": (170, 190, 220), "abil_dmg": (200, 120, 255), "shield_dur": (120, 255, 170),
    "stealth": (150, 150, 210), "slowed_dmg": (120, 180, 255), "pulse_rad": (0, 230, 255), "blink": (255, 70, 210),
}


def B(name, desc, key, val, only=None, for_=None):
    return dict(name=name, desc=desc, key=key, val=val, only=only, for_=for_)


# 80 баффов между уровнями: по 4 на каждый уровень с 1 по 20
BUFFS = {
    1: [B("Калибровка ствола", "+3% к урону пуль", "dmg", .03),
        B("Лёгкие сервоприводы", "+3% к скорости передвижения", "speed", .03),
        B("Малый магнит", "+8% к радиусу подбора предметов", "pickup", .08),
        B("Тонкая настройка", "+2% к шансу критического попадания", "crit", .02)],
    2: [B("Быстрый спуск", "+3% к скорострельности", "firerate", .03),
        B("Укреплённый корпус", "+5 к максимальному HP", "maxhp_flat", 5),
        B("Энергосбережение", "+3% к скорости восстановления способности", "cdr", .03),
        B("Цепкий прицел", "+2% к дальности авто-прицела", "aim", .02)],
    3: [B("Осколочные пули", "+3% к урону по площади (x2 для BULWARK)", "area", .03, for_="BULWARK"),
        B("Пробивной заряд", "+2% к шансу пробить врага (x2 для SPECTRE)", "pierce", .02, for_="SPECTRE"),
        B("Быстрая перезарядка", "-3% к времени между выстрелами", "firerate", .03),
        B("Лёгкий шаг", "-3% к шуму (враги медленнее замечают вас)", "stealth", .03)],
    4: [B("Стальной сердечник", "+4% к урону по боссам", "boss_dmg", .04),
        B("Уклонение", "+3% к шансу не получить урон", "dodge", .03),
        B("Второе дыхание", "+5% к эффективности аптечек", "heal_eff", .05),
        B("Энергоячейка", "+3% к запасу способности (быстрее зарядка)", "cdr", .03)],
    5: [B("Двойной выстрел", "+3% к шансу выпустить 2 пули вместо 1", "double", .03),
        B("Бронепластина", "+4% к снижению урона от пуль", "armor_bullet", .04),
        B("Быстрый рывок", "+4% к скорости рывка (BLINK)", "blink", .04, only="SPECTRE"),
        B("Щитовая эмпатия", "+4% к длительности щитов (x2 для BULWARK)", "shield_dur", .04, for_="BULWARK")],
    6: [B("Ядро импульса", "+4% к радиусу PULSE (NOVA)", "pulse_rad", .04, only="NOVA"),
        B("Термостойкость", "+4% к защите (огонь)", "armor", .04),
        B("Холодный расчёт", "+3% к урону по замедленным врагам", "slowed_dmg", .03),
        B("Меткий глаз", "+3% к шансу критического удара", "crit", .03)],
    7: [B("Усиленный каркас", "+6 к максимальному HP", "maxhp_flat", 6),
        B("Быстрые ноги", "+4% к скорости передвижения", "speed", .04),
        B("Экономия энергии", "-4% к стоимости способности", "acd_cost", .04),
        B("Дальний захват", "+5% к радиусу подбора", "pickup", .05)],
    8: [B("Разгон", "+4% к скорострельности", "firerate", .04),
        B("Крепкая броня", "+5% к защите", "armor", .05),
        B("Точный выстрел", "+4% к урону в слабую точку (крит)", "crit_dmg", .04),
        B("Комбо-мастер", "+5% к длительности комбо", "combo_dur", .05)],
    9: [B("Мощный заряд", "+5% к урону", "dmg", .05),
        B("Ловкость", "+4% к шансу уклонения", "dodge", .04),
        B("Быстрый подбор", "+6% к скорости подбора предметов", "pickup_speed", .06),
        B("Стойкость", "+5% к сопротивлению отбрасыванию", "knock_res", .05)],
    10: [B("Ядро перегрузки", "+5% к урону способности", "abil_dmg", .05),
         B("Ремонтный дрон", "Восстановление HP вне боя +0.5%/сек", "regen", .005),
         B("Сканер", "+5% к радиусу обнаружения врагов", "aim", .05),
         B("Ускорение", "+5% к скорости передвижения", "speed", .05)],
    11: [B("Разрывной заряд", "+5% к урону по области", "area", .05),
         B("Бронебой", "+5% к пробитию", "pierce", .05),
         B("Быстрая реакция", "+5% к шансу блока (парирование)", "block", .05),
         B("Энергетический щит", "+5% к эффективности щитов", "shield_dur", .05)],
    12: [B("Двойная порция", "+5% к шансу двойного выстрела", "double", .05),
         B("Крепкий корпус", "+6 к максимальному HP", "maxhp_flat", 6),
         B("Лёгкие ноги", "+5% к скорости передвижения", "speed", .05),
         B("Точность", "+5% к шансу критического удара", "crit", .05)],
    13: [B("Усиленный импульс", "+6% к радиусу PULSE (NOVA)", "pulse_rad", .06, only="NOVA"),
         B("Быстрый блинк", "+6% к скорости BLINK (SPECTRE)", "blink", .06, only="SPECTRE"),
         B("Долгий щит", "+6% к длительности AEGIS и щитов", "shield_dur", .06),
         B("Меткость", "+5% к урону", "dmg", .05)],
    14: [B("Скорострельность", "+6% к скорострельности", "firerate", .06),
         B("Броня", "+6% к защите", "armor", .06),
         B("Энергия", "+6% к восстановлению способности", "cdr", .06),
         B("Магнит", "+7% к радиусу подбора", "pickup", .07)],
    15: [B("Критический заряд", "+6% к шансу крита", "crit", .06),
         B("Уклонение", "+5% к шансу уклонения", "dodge", .05),
         B("Стойкость", "+6% к сопротивлению отбрасыванию", "knock_res", .06),
         B("Комбо", "+6% к длительности комбо", "combo_dur", .06)],
    16: [B("Мощь", "+7% к урону", "dmg", .07),
         B("Скорость", "+6% к скорости передвижения", "speed", .06),
         B("HP", "+7 к максимальному HP", "maxhp_flat", 7),
         B("Способность", "+6% к урону способности", "abil_dmg", .06)],
    17: [B("Пробитие", "+6% к шансу пробить врага", "pierce", .06),
         B("Область", "+6% к урону по области", "area", .06),
         B("Броня", "+6% к защите", "armor", .06),
         B("Энергия", "+6% к восстановлению способности", "cdr", .06)],
    18: [B("Крит", "+7% к шансу крита", "crit", .07),
         B("Скорострельность", "+7% к скорострельности", "firerate", .07),
         B("HP", "+8 к максимальному HP", "maxhp_flat", 8),
         B("Скорость", "+6% к скорости передвижения", "speed", .06)],
    19: [B("Урон", "+8% к урону", "dmg", .08),
         B("Защита", "+7% к защите", "armor", .07),
         B("Способность", "+7% к урону способности", "abil_dmg", .07),
         B("Магнит", "+8% к радиусу подбора", "pickup", .08)],
    20: [B("Мастерство", "+8% к урону", "dmg", .08),
         B("Быстрота", "+7% к скорости передвижения", "speed", .07),
         B("Стойкость", "+8 к максимальному HP", "maxhp_flat", 8),
         B("Перегрузка", "+7% к скорострельности", "firerate", .07)],
}


def buff_view(b, ch):
    """Что реально получит персонаж ch от баффа b (name, desc, key, val)."""
    if b["only"] and b["only"] != ch:   # способность чужого персонажа -> общий аналог
        return b["name"], "+%g%% к скорости восстановления способности" % round(b["val"] * 100), "cdr", b["val"]
    v, d = b["val"], b["desc"]
    if b["for_"] == ch:
        v *= 2
    return b["name"], d, b["key"], v


def _tiers(names, desc, fn, prices=(10, 16, 24), pcts=(.03, .05, .07)):
    return [(names[i], desc % round(pcts[i] * 100), prices[i], fn(pcts[i])) for i in range(3)]


_CONS = [
    ("Малый ремкомплект", "Восстанавливает 15 HP", 8, ("heal", 15)),
    ("Средний ремкомплект", "Восстанавливает 30 HP", 14, ("heal", 30)),
    ("Энергоячейка", "Мгновенно сбрасывает кулдаун способности", 12, ("cdreset",)),
    ("Стимулятор скорости", "+5% к скорости на 10 сек", 8, ("timed", "speed", .05, 10)),
    ("Стимулятор урона", "+5% к урону на 10 сек", 8, ("timed", "dmg", .05, 10)),
    ("Стимулятор брони", "+5% к защите на 10 сек", 8, ("timed", "armor", .05, 10)),
    ("Антидот", "Снимает дебаффы, +10 HP", 6, ("cure",)),
    ("Термощит", "+5% к защите (огонь) на 15 сек", 8, ("timed", "armor", .05, 15)),
    ("Криощит", "+5% к защите (холод) на 15 сек", 8, ("timed", "armor", .05, 15)),
    ("Электрощит", "+5% к защите (ток) на 15 сек", 8, ("timed", "armor", .05, 15)),
    ("Малый щит", "Поглощает 10 урона", 10, ("absorb", 10)),
    ("Средний щит", "Поглощает 25 урона", 20, ("absorb", 25)),
    ("Ускоритель", "+10% к скорости на 5 сек", 6, ("timed", "speed", .10, 5)),
    ("Замедлитель времени", "Замедляет врагов на 5% на 3 сек", 8, ("slow", .05, 3)),
    ("Дымовая шашка", "Враги стреляют на 10% неточнее, 5 сек", 8, ("smoke", 5)),
    ("Флешка", "Ослепляет врагов на 2 сек", 10, ("blind", 2)),
    ("Малый магнит", "+10% к радиусу подбора на 15 сек", 6, ("timed", "pickup", .10, 15)),
    ("Комбо-бустер", "+10% к длительности комбо на 10 сек", 6, ("timed", "combo_dur", .10, 10)),
    ("Крит-бустер", "+5% к шансу крита на 10 сек", 8, ("timed", "crit", .05, 10)),
    ("Скорострел", "+10% к скорострельности на 10 сек", 8, ("timed", "firerate", .10, 10)),
    ("Бронебойный заряд", "+10% к пробитию на 10 сек", 8, ("timed", "pierce", .10, 10)),
    ("Осколочный заряд", "+10% к урону по области на 10 сек", 8, ("timed", "area", .10, 10)),
    ("Ремонтный дрон", "Восстанавливает 5 HP/сек в течение 5 сек", 14, ("timed", "regen_flat", 5, 5)),
    ("Энергодрон", "Способность восстанавливается на 50% быстрее 5 сек", 12, ("timed", "cdr", .5, 5)),
    ("Малый аптечный набор", "+20% к эффективности лечения на 15 сек", 8, ("timed", "heal_eff", .2, 15)),
]

_WEAP = [
    ("Малый калибр", "+3% к урону пуль", 12, ("stat", "dmg", .03)),
    ("Средний калибр", "+5% к урону пуль", 18, ("stat", "dmg", .05)),
    ("Крупный калибр", "+7% к урону пуль", 26, ("stat", "dmg", .07)),
    ("Бронебойные пули", "+5% к пробитию", 16, ("stat", "pierce", .05)),
    ("Разрывные пули", "+5% к урону по области", 16, ("stat", "area", .05)),
    ("Критические пули", "+5% к шансу крита", 18, ("stat", "crit", .05)),
    ("Быстрые пули", "+5% к скорости полёта пуль", 12, ("stat", "bullet_speed", .05)),
    ("Тяжёлые пули", "+5% к отбрасыванию врагов", 12, ("stat", "knock", .05)),
    ("Лёгкие пули", "+5% к скорострельности", 16, ("stat", "firerate", .05)),
    ("Двойной выстрел", "+5% к шансу двойного выстрела", 20, ("stat", "double", .05)),
    ("Тройной выстрел", "+3% к шансу тройного выстрела", 22, ("stat", "triple", .03)),
    ("Пробивной заряд", "+5% к шансу пробить врага", 16, ("stat", "pierce", .05)),
    ("Осколочный заряд", "+5% к урону по площади", 16, ("stat", "area", .05)),
    ("Точный выстрел", "+5% к точности", 14, ("stat", "accuracy", .05)),
    ("Дальний выстрел", "+5% к дальности", 12, ("stat", "bullet_range", .05)),
    ("Ближний выстрел", "+5% к урону вблизи", 14, ("stat", "close_dmg", .05)),
    ("Малый глушитель", "-5% к шуму выстрела", 12, ("stat", "stealth", .05)),
    ("Крепкий ствол", "+5% к урону критов (прочность)", 14, ("stat", "crit_dmg", .05)),
    ("Быстрый ствол", "+5% к скорострельности", 16, ("stat", "firerate", .05)),
    ("Точный ствол", "+5% к точности", 14, ("stat", "accuracy", .05)),
    ("Мощный ствол", "+5% к урону", 18, ("stat", "dmg", .05)),
    ("Лёгкий ствол", "+5% к скорости передвижения", 14, ("stat", "speed", .05)),
    ("Тяжёлый ствол", "+5% к отбрасыванию", 12, ("stat", "knock", .05)),
    ("Двойной ствол", "+5% к шансу двойного выстрела", 20, ("stat", "double", .05)),
    ("Тройной ствол", "+3% к шансу тройного выстрела", 22, ("stat", "triple", .03)),
]

_ARMOR = (
    _tiers(("Малый бронежилет", "Средний бронежилет", "Тяжёлый бронежилет"), "+%d%% к защите",
           lambda v: ("stat", "armor", v)) +
    _tiers(("Малый шлем", "Средний шлем", "Тяжёлый шлем"), "+%d%% к защите от пуль (голова)",
           lambda v: ("stat", "armor_bullet", v)) +
    _tiers(("Малые перчатки", "Средние перчатки", "Тяжёлые перчатки"), "+%d%% к защите от касаний (руки)",
           lambda v: ("stat", "armor_contact", v)) +
    _tiers(("Малые сапоги", "Средние сапоги", "Тяжёлые сапоги"), "+%d%% к скорости",
           lambda v: ("stat", "speed", v)) +
    _tiers(("Малый щит", "Средний щит", "Тяжёлый щит"), "+%d%% к шансу блока",
           lambda v: ("stat", "block", v)) +
    _tiers(("Малый оберег", "Средний оберег", "Тяжёлый оберег"), "-%d%% урона от боссов (оберег)",
           lambda v: ("stat", "armor_boss", v)) +
    _tiers(("Малый амулет", "Средний амулет", "Тяжёлый амулет"), "+%d%% к максимальному HP",
           lambda v: ("maxhp_pct", v), prices=(14, 22, 32)) +
    _tiers(("Малый плащ", "Средний плащ", "Тяжёлый плащ"), "+%d%% к уклонению",
           lambda v: ("stat", "dodge", v)) +
    [("Малый ремень", "+3% к максимальному HP (вместо веса)", 12, ("maxhp_pct", .03))]
)

_TOOLS = (
    [("Малый фонарь", "Дальность прицела и подбора +10% на 30 сек", 10, ("timed2", ("aim", "pickup"), .10, 30)),
     ("Средний фонарь", "Дальность прицела и подбора +20% на 60 сек", 16, ("timed2", ("aim", "pickup"), .20, 60)),
     ("Тяжёлый фонарь", "Дальность прицела и подбора +30% на 90 сек", 24, ("timed2", ("aim", "pickup"), .30, 90)),
     ("Малый компас", "Стрелка на ближайшего врага (до конца забега)", 10, ("compass", "enemy")),
     ("Средний компас", "Стрелка на ближайший предмет (до конца забега)", 12, ("compass", "item")),
     ("Тяжёлый компас", "Стрелка на босса (до конца забега)", 14, ("compass", "boss")),
     ("Малый свисток", "Слабый союзник на 10 сек", 14, ("whistle", 10, 0.6)),
     ("Средний свисток", "Средний союзник на 15 сек", 20, ("whistle", 15, 1.0)),
     ("Тяжёлый свисток", "Сильный союзник на 20 сек", 28, ("whistle", 20, 1.5))] +
    _tiers(("Малый ключ", "Средний ключ", "Тяжёлый ключ"), "+%d%% монет с врагов (ключ к сокровищам)",
           lambda v: ("stat", "coin", v * 1.0), prices=(10, 16, 24), pcts=(.05, .10, .15)) +
    [("Малый молоток", "Ремонт: +0.5% HP/сек вне боя", 12, ("stat", "regen", .005)),
     ("Средний молоток", "Ремонт: +1% HP/сек вне боя", 18, ("stat", "regen", .010)),
     ("Тяжёлый молоток", "Ремонт: +1.5% HP/сек вне боя", 26, ("stat", "regen", .015))] +
    _tiers(("Малый нож", "Средний нож", "Тяжёлый нож"), "+%d%% к шансу выпадения аптечек",
           lambda v: ("stat", "heal_drop", v), prices=(12, 18, 26), pcts=(.05, .10, .15)) +
    _tiers(("Малый котелок", "Средний котелок", "Тяжёлый котелок"), "+%d%% к эффективности лечения",
           lambda v: ("stat", "heal_eff", v), prices=(12, 18, 26), pcts=(.05, .10, .15)) +
    _tiers(("Малый бинокль", "Средний бинокль", "Тяжёлый бинокль"), "+%d%% к дальности обзора (авто-прицел)",
           lambda v: ("stat", "aim", v), prices=(10, 16, 24), pcts=(.05, .10, .15)) +
    [("Малый талисман удачи", "+5% к шансу найти больше монет", 12, ("stat", "coin", .05))]
)

SHOP = {
    "basic": [
        ("Аптечка", "Лечит 50% здоровья", 12, ("heal_pct", .5)),
        ("Щит", "8 сек. неуязвимости в начале уровня", 18, ("shield_t", 8)),
        ("Пуля", "Скорострельность +11%", 22, ("rate_mult", .9)),
        ("Еда", "Макс. здоровье +20", 22, ("maxhp_flat", 20)),
        ("Кровь поверженных", "Урон +15%", 28, ("dmg_mult", 1.15)),
    ],
    "cons": _CONS, "weap": _WEAP, "armor": _ARMOR, "tools": _TOOLS,
}
SHOP_TABS = [("ОСНОВНОЕ", "basic", (255, 210, 70)), ("РАСХОДНИКИ", "cons", (120, 255, 160)),
             ("ОРУЖИЕ", "weap", (255, 120, 100)), ("БРОНЯ", "armor", (130, 190, 255)),
             ("ИНСТРУМЕНТЫ", "tools", (220, 150, 255))]


def theme_for(level):
    return THEMES[min(4, (level - 1) // 10)]


def pick_kind(lvl):
    w = {"drone": max(2.0, 10 - lvl * 0.3)}
    if lvl >= 2:
        w["gunner"] = 3 + min(lvl, 20) * 0.2
    if lvl >= 3:
        w["dasher"] = 2 + min(lvl, 20) * 0.2
    if lvl >= 4:
        w["brute"] = 1 + min(lvl, 30) * 0.1
    if lvl >= 5:
        w["splitter"] = 2 + min(lvl, 20) * 0.1
    if lvl >= 6:
        w["swarmer"] = 2.0
    if lvl >= 8:
        w["sniper"] = 1.5 + min(lvl, 30) * 0.05
    if lvl >= 12:
        w["exploder"] = 2.0
    if lvl >= 15:
        w["healer"] = 1.0
    if lvl >= 18:
        w["spinner"] = 1.0
    boost = 2.0 if (lvl - 1) % 10 < 3 else 1.0   # в первых уровнях блока новички встречаются чаще
    if lvl >= 11:
        w.update(orbiter=2.0 * boost if lvl < 21 else 1.5, layer=1.6 * boost if lvl < 21 else 1.2,
                 bouncer=1.8 * boost if lvl < 21 else 1.4)
    if lvl >= 21:
        w.update(mortar=1.8 * boost if lvl < 31 else 1.4, teleporter=1.8 * boost if lvl < 31 else 1.4,
                 summoner=1.0 * boost if lvl < 31 else 0.8)
    if lvl >= 31:
        w.update(beamer=1.6 * boost if lvl < 41 else 1.3, frost=1.8 * boost if lvl < 41 else 1.4,
                 buffer=1.0 * boost if lvl < 41 else 0.8)
    if lvl >= 41:
        w.update(ghost=1.8 * boost, gravitron=1.2 * boost, missile=1.6 * boost)
    return random.choices(list(w), list(w.values()))[0]


# ------------------------------------------------------------------ input
def finger_to_logical(fx, fy):
    ww, wh = pygame.display.get_window_size()
    sc = min(ww / W, wh / H)
    ox, oy = (ww - W * sc) / 2, (wh - H * sc) / 2
    return V((fx * ww - ox) / sc, (fy * wh - oy) / sc)


class Input:
    def __init__(self):
        self.keys = set()
        self.touch = False
        # Координаты пальца: новые SDL уже пересчитывают их под масштаб игры ("direct"),
        # старые отдают координаты окна ("window"). Режим определяется автоматически
        # по совпадению с эмулированным мышиным касанием.
        self.fmode = "direct"
        self.votes = {"direct": 0, "window": 0}
        self.last_cand = None    # (direct, window, time)
        self.last_mouse = None   # (pos, time)
        self.reset()

    def _vote(self, cand, mpos):
        d, w = cand[0], cand[1]
        dd, dw = (d - mpos).length(), (w - mpos).length()
        if abs(dd - dw) > 30:
            self.votes["direct" if dd < dw else "window"] += 1
            self.fmode = "window" if self.votes["window"] > self.votes["direct"] else "direct"

    def _fpos(self, e):
        d = V(e.x * W, e.y * H)
        w = finger_to_logical(e.x, e.y)
        now = pygame.time.get_ticks()
        self.last_cand = (d, w, now)
        if self.last_mouse and now - self.last_mouse[1] < 150:
            self._vote(self.last_cand, self.last_mouse[0])
        return d if self.fmode == "direct" else w

    def _mouse_seen(self, mpos):
        now = pygame.time.get_ticks()
        self.last_mouse = (mpos, now)
        if self.last_cand and now - self.last_cand[2] < 150:
            self._vote(self.last_cand, mpos)

    def reset(self):
        self.ptr = {}
        self.joy_id = None
        self.joy_origin = V()
        self.taps = []
        self.ability_pressed = False
        self.ability_buf = 0.0
        self.pause_pressed = False

    def end_frame(self, dt=1 / 60):
        self.taps = []
        self.ability_pressed = False
        self.pause_pressed = False
        self.ability_buf = max(0.0, self.ability_buf - dt)

    def handle(self, e):
        t = e.type
        if t in (pygame.MOUSEBUTTONDOWN, pygame.MOUSEMOTION):
            self._mouse_seen(V(e.pos))
        if t == pygame.FINGERDOWN:
            self.touch = True
            self._down(e.finger_id, self._fpos(e))
        elif t == pygame.FINGERMOTION:
            self.touch = True
            if e.finger_id in self.ptr:
                new = self._fpos(e)
                old = self.ptr[e.finger_id]
                self.ptr[e.finger_id] = new
                # палец заехал на кнопку способности - тоже засчитываем
                if e.finger_id != self.joy_id and (new - V(ABILITY_POS)).length() < ABILITY_HIT \
                        and (old - V(ABILITY_POS)).length() >= ABILITY_HIT:
                    self.ability_pressed = True
                    self.ability_buf = ABILITY_BUFFER
        elif t == pygame.FINGERUP:
            self._up(e.finger_id)
        elif t == pygame.MOUSEBUTTONDOWN and e.button == 1 and not self.touch:
            self._down("m", V(e.pos))
        elif t == pygame.MOUSEMOTION and "m" in self.ptr and not self.touch:
            self.ptr["m"] = V(e.pos)
        elif t == pygame.MOUSEBUTTONUP and e.button == 1:
            self._up("m")
        elif t == pygame.KEYDOWN:
            self.keys.add(e.key)
            if e.key in (pygame.K_SPACE, pygame.K_LSHIFT, pygame.K_e):
                self.ability_pressed = True
                self.ability_buf = ABILITY_BUFFER
            if e.key in (pygame.K_p, pygame.K_ESCAPE):
                self.pause_pressed = True
        elif t == pygame.KEYUP:
            self.keys.discard(e.key)

    def _down(self, pid, pos):
        self.ptr[pid] = pos
        self.taps.append(pos.copy())
        if (pos - V(ABILITY_POS)).length() < ABILITY_HIT:
            self.ability_pressed = True
            self.ability_buf = ABILITY_BUFFER
        elif pos.x < W * 0.6 and self.joy_id is None and (pos - V(PAUSE_POS)).length() > PAUSE_HIT:
            self.joy_id = pid
            self.joy_origin = pos.copy()

    def _up(self, pid):
        self.ptr.pop(pid, None)
        if pid == self.joy_id:
            self.joy_id = None

    def move_vector(self):
        if self.joy_id in self.ptr:
            d = (self.ptr[self.joy_id] - self.joy_origin) / 60
            if d.length() > 1:
                d.normalize_ip()
            return d if d.length() > 0.18 else V()
        k = self.keys
        v = V((pygame.K_d in k or pygame.K_RIGHT in k) - (pygame.K_a in k or pygame.K_LEFT in k),
              (pygame.K_s in k or pygame.K_DOWN in k) - (pygame.K_w in k or pygame.K_UP in k))
        return v.normalize() if v.length() > 0 else v


# --------------------------------------------------------------- entities
class Bullet:
    def __init__(s, pos, vel, dmg, r, life, pierce, color, friendly=True, poison=False):
        s.pos, s.vel, s.dmg, s.r, s.life = V(pos), V(vel), dmg, r, life
        s.pierce, s.color, s.friendly, s.poison = pierce, color, friendly, poison
        s.hit = set()
        s.alive = True
        s.knock = 1.0
        s.slow = False
        s.home = 0.0

    def update(s, dt):
        s.pos += s.vel * dt
        s.life -= dt
        if s.life <= 0 or not ARENA.inflate(60, 60).collidepoint(s.pos):
            s.alive = False

    def draw(s, cv):
        p = (int(s.pos.x), int(s.pos.y))
        glow(cv, p, s.r * 3, mul(s.color, 0.55))
        if s.friendly and s.vel.length_squared() > 0:
            tail = s.pos - s.vel.normalize() * (s.r * 3)
            pygame.draw.line(cv, mul(s.color, 0.7), tail, s.pos, max(2, s.r))
        pygame.draw.circle(cv, (255, 255, 255), p, max(2, s.r - 1))


class Pickup:
    def __init__(s, pos, kind, val=1):
        s.pos, s.kind, s.val = V(pos), kind, val
        s.life = 12.0 if kind == "coin" else 15.0
        s.t = random.random() * 6

    def draw(s, cv):
        s.t += 0.05
        if s.life < 3 and int(s.life * 8) % 2:
            return
        p = (int(s.pos.x), int(s.pos.y + math.sin(s.t) * 3))
        if s.kind == "coin":
            glow(cv, p, 20, (110, 90, 20))
            pygame.draw.circle(cv, (255, 210, 60), p, 8)
            pygame.draw.circle(cv, (255, 245, 170), p, 8, 2)
            pygame.draw.circle(cv, (200, 150, 20), p, 3)
            return
        col = (80, 255, 130) if s.kind == "hp" else (255, 230, 70)
        glow(cv, p, 30, mul(col, 0.6))
        pygame.draw.circle(cv, (10, 14, 24), p, 13)
        pygame.draw.circle(cv, col, p, 13, 2)
        if s.kind == "hp":
            pygame.draw.rect(cv, col, (p[0] - 2, p[1] - 7, 4, 14))
            pygame.draw.rect(cv, col, (p[0] - 7, p[1] - 2, 14, 4))
        else:
            pygame.draw.polygon(cv, col, [(p[0] + 2, p[1] - 8), (p[0] - 5, p[1] + 1), (p[0], p[1] + 1),
                                          (p[0] - 2, p[1] + 8), (p[0] + 5, p[1] - 2), (p[0], p[1] - 2)])


class Enemy:
    def __init__(s, kind, pos, lvl, delay=0.7):
        c = ENEMY[kind]
        s.kind, s.pos, s.r = kind, V(pos), c["r"]
        s.maxhp = s.hp = c["hp"] * (1 + 0.08 * (lvl - 1)) * DIFF["hp"]
        s.speed = c["speed"] * min(1.6, 1 + 0.012 * (lvl - 1)) * DIFF["spd"]
        s.color, s.score = c["color"], c["score"]
        s.dmg = c["dmg"] * (1 + 0.015 * (lvl - 1)) * DIFF["dmg"]
        s.spawn, s.flash, s.dead = delay, 0.0, False
        s.cd = random.uniform(0.6, 1.8)
        s.state, s.st = "chase", random.uniform(1.5, 3.0)
        s.dir, s.kb, s.shield_cd = V(1, 0), V(), 0.0
        s.sgn = random.choice((-1, 1))
        s.poison_t = 0.0
        s.wob = random.random() * 6
        s.tp = None
        s.spin = random.random() * 6
        s.ghost, s.haste, s.bv = False, 0.0, None

    def update(s, g, dt):
        if s.spawn > 0:
            s.spawn -= dt
            return
        s.flash = max(0, s.flash - dt)
        s.shield_cd = max(0, s.shield_cd - dt)
        if g.blind_t > 0:
            return
        to = g.player.pos - s.pos
        dist = to.length() or 1
        d = to / dist
        move = V()
        k = s.kind
        if k in ("drone", "splitter", "exploder"):
            move = d * s.speed
        elif k == "swarmer":
            move = d * s.speed + V(-d.y, d.x) * math.sin(g.t * 6 + s.wob) * 70
        elif k == "gunner":
            if dist > 280:
                move = d * s.speed
            elif dist < 190:
                move = -d * s.speed
            else:
                move = V(-d.y, d.x) * s.speed * 0.6 * s.sgn
            s.cd -= dt
            if s.cd <= 0:
                s.cd = (random.uniform(2.1, 3.1) - min(0.5, g.level * 0.02)) * DIFF["cd"]
                g.enemy_bullet(s.pos, math.atan2(d.y, d.x), min(380, 230 + g.level * 5))
        elif k == "dasher":
            s.st -= dt
            if s.state == "chase":
                move = d * s.speed
                if s.st <= 0:
                    s.state, s.st, s.dir = "aim", 0.55, d
            elif s.state == "aim":
                s.dir = d
                if s.st <= 0:
                    s.state, s.st, s.dir = "dash", 0.45, d
            else:
                move = s.dir * 560
                if s.st <= 0:
                    s.state, s.st = "chase", random.uniform(1.8, 3.0)
        elif k == "brute":
            move = d * s.speed
            if g.level >= 6:
                s.cd -= dt
                if s.cd <= 0:
                    s.cd = 4.8 * DIFF["cd"]
                    g.enemy_ring(s.pos, 6, 190)
        elif k == "sniper":
            if s.state == "chase":
                if dist > 520:
                    move = d * s.speed
                elif dist < 320:
                    move = -d * s.speed
                s.cd -= dt
                if s.cd <= 0:
                    s.state, s.st = "aim", 1.0
            else:
                if s.st > 0.3:
                    s.dir = d
                s.st -= dt
                if s.st <= 0:
                    g.enemy_bullet(s.pos, math.atan2(s.dir.y, s.dir.x), 520, None, (255, 255, 140))
                    s.state, s.cd = "chase", random.uniform(2.6, 3.6) * DIFF["cd"]
        elif k == "healer":
            if dist < 260:
                move = -d * s.speed
            elif dist > 360:
                move = d * s.speed
            else:
                move = V(-d.y, d.x) * s.speed * 0.5 * s.sgn
            s.cd -= dt
            if s.cd <= 0:
                s.cd = 2.8
                g.ring(s.pos, 170, s.color, 0.5, 3)
                for o in g.enemies:
                    if o is not s and not o.dead and o.kind != "boss" and o.spawn <= 0 \
                            and (o.pos - s.pos).length() < 170:
                        o.hp = min(o.maxhp, o.hp + o.maxhp * 0.3)
        elif k == "spinner":
            s.spin += dt * 2.2
            if s.tp is None or s.st <= 0 or (s.tp - s.pos).length() < 8:
                s.tp = V(random.randint(ARENA.left + 80, ARENA.right - 80),
                         random.randint(ARENA.top + 80, ARENA.bottom - 80))
                s.st = 6.0
            s.st -= dt
            if (s.tp - s.pos).length() > 8:
                move = safe_norm(s.tp - s.pos) * s.speed
            s.cd -= dt
            if s.cd <= 0:
                s.cd = 0.7 * DIFF["cd"]
                for i in range(3):
                    g.enemy_bullet(s.pos, s.spin + i * math.tau / 3, 150, None, (255, 230, 80))
        elif k == "orbiter":
            tang = V(-d.y, d.x) * s.sgn
            move = tang * s.speed + d * clamp(dist - 230, -80, 80) * 1.2
            s.cd -= dt
            if s.cd <= 0:
                s.cd = random.uniform(2.2, 3.2) * DIFF["cd"]
                g.enemy_bullet(s.pos, math.atan2(d.y, d.x), 240)
        elif k == "layer":
            if s.tp is None or s.st <= 0 or (s.tp - s.pos).length() < 10:
                s.tp = V(random.randint(ARENA.left + 60, ARENA.right - 60),
                         random.randint(ARENA.top + 60, ARENA.bottom - 60))
                s.st = 4.0
            s.st -= dt
            move = safe_norm(s.tp - s.pos) * s.speed
            s.cd -= dt
            if s.cd <= 0:
                s.cd = 1.9 * DIFF["cd"]
                g.enemy_bullet(s.pos, 0, 0, None, (230, 230, 100), 8, False, 0.0, 7.0)   # мина
        elif k == "bouncer":
            if s.bv is None:
                a0 = random.random() * math.tau
                s.bv = V(math.cos(a0), math.sin(a0))
            s.bv = safe_norm(s.bv + d * 0.35 * dt)
            nx = s.pos.x + s.bv.x * s.speed * 1.8 * dt
            ny = s.pos.y + s.bv.y * s.speed * 1.8 * dt
            if nx < ARENA.left + s.r or nx > ARENA.right - s.r:
                s.bv.x = -s.bv.x
            if ny < ARENA.top + s.r or ny > ARENA.bottom - s.r:
                s.bv.y = -s.bv.y
            move = s.bv * s.speed * 1.8
        elif k == "mortar":
            if dist < 260:
                move = -d * s.speed
            elif dist > 380:
                move = d * s.speed
            s.cd -= dt
            if s.cd <= 0:
                s.cd = random.uniform(3.0, 4.0) * DIFF["cd"]
                g.zones.append(dict(pos=g.player.pos.copy(), t=1.3, tot=1.3, r=62, dmg=s.dmg * 1.1))
        elif k == "teleporter":
            if s.state == "burst":
                s.cd -= dt
                if s.cd <= 0:
                    base = math.atan2(d.y, d.x)
                    for i in (-1, 0, 1):
                        g.enemy_bullet(s.pos, base + i * 0.22, 250)
                    s.state, s.st = "chase", random.uniform(2.5, 3.5) * DIFF["cd"]
            else:
                move = d * s.speed * 0.6
                s.st -= dt
                if s.st <= 0:
                    g.fx(s.pos, s.color, 14, 220, 0.4, 3)
                    a0 = random.random() * math.tau
                    np_ = g.player.pos + V(math.cos(a0), math.sin(a0)) * random.uniform(190, 260)
                    s.pos = V(clamp(np_.x, ARENA.left + s.r, ARENA.right - s.r),
                              clamp(np_.y, ARENA.top + s.r, ARENA.bottom - s.r))
                    g.fx(s.pos, s.color, 14, 220, 0.4, 3)
                    s.state, s.cd = "burst", 0.5
        elif k == "summoner":
            if dist < 280:
                move = -d * s.speed
            elif dist > 380:
                move = d * s.speed
            s.cd -= dt
            if s.cd <= 0:
                s.cd = 6.0 * DIFF["cd"]
                if sum(1 for o in g.enemies if o.kind == "drone" and not o.dead) < 8:
                    g.ring(s.pos, 60, s.color, 0.4, 3)
                    for kx in (-1, 1):
                        g.spawn_enemy("drone", s.pos + V(kx * 34, 0), 0.5)
        elif k == "beamer":
            if s.state == "chase":
                if dist > 420:
                    move = d * s.speed
                elif dist < 280:
                    move = -d * s.speed
                s.cd -= dt
                if s.cd <= 0:
                    s.state, s.st = "aim", 1.4
            elif s.state == "aim":
                if s.st > 0.4:
                    s.dir = d
                s.st -= dt
                if s.st <= 0:
                    s.state, s.st = "fire", 0.3
                    pl = g.player
                    if pl.alive and seg_dist(pl.pos, s.pos, s.pos + s.dir * 1500) < pl.r + 9:
                        g.hurt_player(s.dmg, 0.6)
                    g.shake = max(g.shake, 5)
            else:
                s.st -= dt
                if s.st <= 0:
                    s.state, s.cd = "chase", random.uniform(3.0, 4.2) * DIFF["cd"]
        elif k == "frost":
            if dist > 280:
                move = d * s.speed
            elif dist < 190:
                move = -d * s.speed
            else:
                move = V(-d.y, d.x) * s.speed * 0.6 * s.sgn
            s.cd -= dt
            if s.cd <= 0:
                s.cd = random.uniform(2.3, 3.2) * DIFF["cd"]
                g.enemy_bullet(s.pos, math.atan2(d.y, d.x), 200, None, (150, 220, 255), 8, True)
        elif k == "buffer":
            if dist < 300:
                move = -d * s.speed
            elif dist > 420:
                move = d * s.speed
            for o in g.enemies:
                if o is not s and not o.dead and o.spawn <= 0 and o.kind != "boss" \
                        and (o.pos - s.pos).length() < 210:
                    o.haste = 0.3
        elif k == "ghost":
            move = d * s.speed
            s.st -= dt
            if s.st <= 0:
                s.ghost = not s.ghost
                s.st = 1.5 if s.ghost else 2.6
        elif k == "gravitron":
            if dist < 240:
                move = -d * s.speed
            elif dist > 330:
                move = d * s.speed
            if g.player.alive and dist < 380:
                g.player.pos += -d * 95 * dt     # притягивает игрока
            s.cd -= dt
            if s.cd <= 0:
                s.cd = 2.8 * DIFF["cd"]
                g.enemy_bullet(s.pos, math.atan2(d.y, d.x), 190, None, (180, 110, 255), 9)
        elif k == "missile":
            if dist < 300:
                move = -d * s.speed
            elif dist > 400:
                move = d * s.speed
            s.cd -= dt
            if s.cd <= 0:
                s.cd = random.uniform(3.4, 4.4) * DIFF["cd"]
                g.enemy_bullet(s.pos, math.atan2(d.y, d.x), 170, None, (255, 120, 60), 8, False, 2.4, 5.0)
        mult = 1 - min(0.5, g.player.st("stealth"))
        if s.haste > 0:
            s.haste -= dt
            mult *= 1.35
        if g.slow_t > 0:
            mult *= 1 - g.slow_frac
        s.pos += (move * mult + s.kb) * dt
        s.kb *= max(0, 1 - 6 * dt)
        s.pos.x = clamp(s.pos.x, ARENA.left + s.r, ARENA.right - s.r)
        s.pos.y = clamp(s.pos.y, ARENA.top + s.r, ARENA.bottom - s.r)

    def draw(s, g, cv):
        pos = (int(s.pos.x), int(s.pos.y))
        if s.spawn > 0:
            k = s.spawn / 0.7
            pygame.draw.circle(cv, s.color, pos, int(s.r * (1 + 2 * k)), 2)
            pygame.draw.circle(cv, mul(s.color, 0.4), pos, max(2, int(s.r * (1 - k)) + 2))
            return
        hot = s.flash > 0
        col = (255, 255, 255) if hot else s.color
        dark = (210, 210, 210) if hot else mul(s.color, 0.25)
        ang = math.atan2(g.player.pos.y - s.pos.y, g.player.pos.x - s.pos.x)
        if not s.ghost:
            glow(cv, pos, s.r * 2, mul(s.color, 0.5))
        k, r = s.kind, s.r
        ticks = pygame.time.get_ticks()
        if k == "drone":
            pts = rot_poly([(1, 0), (-.8, -.8), (-.4, 0), (-.8, .8)], pos, ang, r * 1.2)
        elif k == "swarmer":
            pts = rot_poly([(1, 0), (-.8, -.8), (-.4, 0), (-.8, .8)], pos, ang, r * 1.3)
        elif k == "gunner":
            pts = rot_poly([(1, 0), (0, -.9), (-1, 0), (0, .9)], pos, ang, r * 1.1)
        elif k == "dasher":
            a2 = math.atan2(s.dir.y, s.dir.x) if s.state != "chase" else ang
            pts = rot_poly([(1.3, 0), (-.7, -.8), (-.3, 0), (-.7, .8)], pos, a2, r)
            if s.state == "aim" and int(s.st * 20) % 2 == 0:
                pygame.draw.line(cv, (255, 70, 70), pos, s.pos + s.dir * 420, 2)
        elif k == "brute":
            pts = rot_poly(ngon(6), pos, ticks / 900, r)
        elif k == "splitter":
            pts = rot_poly(ngon(8), pos, ticks / 500, r)
        elif k == "sniper":
            a2 = math.atan2(s.dir.y, s.dir.x) if s.state == "aim" else ang
            pts = rot_poly([(1.7, 0), (-.5, -.55), (-1, 0), (-.5, .55)], pos, a2, r)
            if s.state == "aim" and (s.st > 0.3 or int(s.st * 40) % 2 == 0):
                pygame.draw.line(cv, (255, 90, 90), pos, s.pos + s.dir * 900, 1 if s.st > 0.3 else 3)
        elif k == "exploder":
            pul = 1 + 0.15 * math.sin(ticks / 90)
            pts = rot_poly([(c * (1 if i % 2 == 0 else 0.6), sn * (1 if i % 2 == 0 else 0.6))
                            for i, (c, sn) in enumerate(ngon(8))], pos, ticks / 700, r * 1.15 * pul)
        elif k == "healer":
            pts = rot_poly([(-1, -.35), (-.35, -.35), (-.35, -1), (.35, -1), (.35, -.35), (1, -.35), (1, .35),
                            (.35, .35), (.35, 1), (-.35, 1), (-.35, .35), (-1, .35)], pos, 0, r * 1.1)
        elif k == "spinner":
            pts = rot_poly(ngon(4, math.pi / 4), pos, s.spin, r * 1.3)
        elif k == "orbiter":
            pts = rot_poly(ngon(5), pos, ticks / 400, r * 1.1)
        elif k == "layer":
            pts = rot_poly([(1.3, -.7), (1.3, .7), (-1.3, .7), (-1.3, -.7)], pos, ang, r * 0.9)
        elif k == "bouncer":
            pts = rot_poly(ngon(10), pos, ticks / 300, r * (1 + 0.08 * math.sin(ticks / 100)))
        elif k == "mortar":
            pts = rot_poly([(-1, -1), (1, -1), (1, 1), (-1, 1)], pos, 0, r * 0.85)
        elif k == "teleporter":
            pts = rot_poly(ngon(4), pos, ticks / 150, r * 1.2)
        elif k == "summoner":
            pts = rot_poly(ngon(8), pos, -ticks / 700, r * 1.05)
        elif k == "beamer":
            a_b = math.atan2(s.dir.y, s.dir.x) if s.state != "chase" else ang
            pts = rot_poly([(1.6, 0), (.3, -.8), (-1, -.5), (-1, .5), (.3, .8)], pos, a_b, r)
            if s.state == "aim" and (s.st > 0.4 or int(s.st * 40) % 2 == 0):
                pygame.draw.line(cv, (255, 90, 90), pos, s.pos + s.dir * 1500, 1 if s.st > 0.4 else 3)
            elif s.state == "fire":
                pygame.draw.line(cv, (255, 120, 120), pos, s.pos + s.dir * 1500, 16)
                pygame.draw.line(cv, (255, 255, 255), pos, s.pos + s.dir * 1500, 6)
        elif k == "frost":
            pts = rot_poly(ngon(6), pos, ticks / 800, r * 1.1)
        elif k == "buffer":
            pts = rot_poly([(math.cos(i * math.pi / 5) * (1 if i % 2 == 0 else .55),
                             math.sin(i * math.pi / 5) * (1 if i % 2 == 0 else .55)) for i in range(10)],
                           pos, ticks / 600, r * 1.2)
            pygame.draw.circle(cv, mul(s.color, 0.35), pos, 210, 1)
        elif k == "ghost":
            pts = rot_poly([(1, 0), (-.2, -1), (-1, -.5), (-.6, 0), (-1, .5), (-.2, 1)], pos, ang, r * 1.1)
        elif k == "gravitron":
            pts = rot_poly(ngon(8), pos, ticks / 1200, r)
        else:  # missile
            pts = rot_poly([(1.3, 0), (-1, -1), (-1, 1)], pos, ang, r)
        if s.ghost:
            pygame.draw.polygon(cv, mul(s.color, 0.4), pts, 2)
            return
        pygame.draw.polygon(cv, dark, pts)
        pygame.draw.polygon(cv, col, pts, 3)
        if k == "brute":
            pygame.draw.circle(cv, col, pos, int(r * 0.4), 3)
            bw = r * 2
            pygame.draw.rect(cv, (40, 40, 40), (pos[0] - bw / 2, pos[1] - r - 10, bw, 4))
            pygame.draw.rect(cv, col, (pos[0] - bw / 2, pos[1] - r - 10, bw * s.hp / s.maxhp, 4))
        elif k == "splitter":
            pygame.draw.circle(cv, col, (pos[0] - 4, pos[1]), 4)
            pygame.draw.circle(cv, col, (pos[0] + 4, pos[1]), 4)
        elif k == "spinner":
            for i in range(3):
                a = s.spin + i * math.tau / 3
                pygame.draw.circle(cv, col, (int(pos[0] + math.cos(a) * r * 0.7), int(pos[1] + math.sin(a) * r * 0.7)), 3)
        elif k == "orbiter":
            pygame.draw.circle(cv, col, (int(pos[0] + math.cos(ticks / 200) * r * 1.7),
                                         int(pos[1] + math.sin(ticks / 200) * r * 1.7)), 4)
        elif k == "mortar":
            pygame.draw.line(cv, col, pos, (pos[0] + math.cos(ang) * r * 1.5, pos[1] + math.sin(ang) * r * 1.5), 5)
        elif k == "frost":
            for i in range(3):
                a = ticks / 800 + i * math.pi / 3
                pygame.draw.line(cv, col, (pos[0] - math.cos(a) * r * .8, pos[1] - math.sin(a) * r * .8),
                                 (pos[0] + math.cos(a) * r * .8, pos[1] + math.sin(a) * r * .8), 2)
        elif k == "summoner":
            pygame.draw.circle(cv, col, pos, int(r * 0.45), 3)
        elif k == "gravitron":
            for i in range(3):
                rr = int(r * 0.4 + ((ticks / 25 + i * 14) % 42))
                pygame.draw.circle(cv, mul(s.color, 0.5), pos, rr, 1)
        elif k == "missile":
            for sg in (-1, 1):
                pygame.draw.circle(cv, col, (int(pos[0] + math.cos(ang + math.pi / 2) * r * 0.5 * sg),
                                             int(pos[1] + math.sin(ang + math.pi / 2) * r * 0.5 * sg)), 3)
        elif k == "bouncer":
            pygame.draw.circle(cv, col, pos, int(r * 0.4), 2)
        if s.poison_t > 0:
            pygame.draw.circle(cv, (110, 255, 80), pos, int(r) + 5, 2)


class Boss(Enemy):
    def __init__(s, g):
        cfg = BOSSES[g.level]
        super().__init__("boss", (W / 2, -90), g.level, delay=0)
        s.name, s.color, s.r = cfg["name"], cfg["color"], cfg["r"]
        s.maxhp = s.hp = float(cfg["hp"]) * DIFF["hp"]
        s.phases, s.sides = cfg["phases"], cfg["sides"]
        s.score = 500 * (g.level // 10)
        s.bcol = lerp_col(cfg["color"], (255, 255, 255), 0.25)
        s.phase, s.t, s.state, s.stun = 1, 0.0, "enter", 0.0
        s.cd, s.cd2, s.cd3, s.cd4, s.cd5, s.cd6 = 2.0, 3.5, 0.1, 6.0, 5.0, 9.0
        s.ang, s.st = 0.0, 0.0
        s.arms = 3 if g.level == 40 else 2
        s.summon_ph = 1 if g.level == 20 else 2
        s.charge_ph = {30: 2, 40: 3, 50: 3}.get(g.level, 99)
        s.ring_bonus = g.level // 10

    def update(s, g, dt):
        s.t += dt
        s.flash = max(0, s.flash - dt)
        p = g.player.pos
        frac = s.hp / s.maxhp
        if s.phases == 2:
            ph = 1 if frac > 0.5 else 2
        else:
            ph = 1 if frac > 0.66 else 2 if frac > 0.33 else 3
        if ph != s.phase:
            s.phase, s.stun = ph, 1.2
            g.phase_change(s)
        if s.state == "enter":
            s.pos.y += 110 * dt
            if s.pos.y >= 125:
                s.state = "fight"
            return
        if s.stun > 0:
            s.stun -= dt
            return
        d = safe_norm(p - s.pos)
        if s.state == "fight":
            tx = W / 2 + math.sin(s.t * (0.45 + 0.15 * ph)) * 300
            ty = 125 + math.sin(s.t * 0.9) * 25
            s.pos += (V(tx, ty) - s.pos) * min(1, 3 * dt)
            s.cd -= dt
            if s.cd <= 0:
                base = math.atan2(d.y, d.x)
                if ph == 1:
                    s.cd, n = 2.1 * DIFF["cd"], 3
                else:
                    s.cd, n = 2.4 * DIFF["cd"], 4
                for i in range(n):
                    g.enemy_bullet(s.pos, base + (i - (n - 1) / 2) * 0.2, 240, None, s.bcol)
            s.cd2 -= dt
            if s.cd2 <= 0:
                s.cd2 = {1: 4.8, 2: 5.0, 3: 4.0}[ph] * DIFF["cd"]
                g.enemy_ring(s.pos, 10 + ph * 2 + s.ring_bonus, 175, s.t, s.bcol)
            if ph >= 2:
                s.cd3 -= dt
                if s.cd3 <= 0:
                    s.cd3 = (0.22 if ph == 2 else 0.17) * (1.2 if s.arms == 3 else 1) * DIFF["cd"]
                    s.ang += 0.42
                    for k in range(s.arms):
                        g.enemy_bullet(s.pos, s.ang + k * math.tau / s.arms, 165, None, s.bcol)
            if ph >= s.summon_ph and ph < 3:
                s.cd4 -= dt
                if s.cd4 <= 0:
                    s.cd4 = 8
                    for k in (-1, 1):
                        g.spawn_enemy("drone", s.pos + V(k * 70, 20))
            if ph >= s.charge_ph:
                s.cd5 -= dt
                if s.cd5 <= 0:
                    s.state, s.st, s.cd5 = "aim", 0.8, 7.0
            s.cd6 -= dt
            if s.cd6 <= 0:
                s.cd6 = 9
                g.pickups.append(Pickup((random.randint(120, W - 120), random.randint(230, H - 80)), "hp"))
        elif s.state == "aim":
            s.dir = d
            s.st -= dt
            if s.st <= 0:
                s.state, s.st = "charge", 0.55
        elif s.state == "charge":
            s.pos += s.dir * 520 * dt
            s.pos.x = clamp(s.pos.x, ARENA.left + s.r, ARENA.right - s.r)
            s.pos.y = clamp(s.pos.y, ARENA.top + s.r, ARENA.bottom - s.r)
            s.st -= dt
            if s.st <= 0:
                s.state = "fight"

    def draw(s, g, cv):
        pos = (int(s.pos.x), int(s.pos.y))
        hot = s.flash > 0
        col = (255, 255, 255) if hot else s.color
        t = s.t
        glow(cv, pos, 120, mul(s.color, 0.55 + 0.15 * s.phase / 3))
        if s.state == "aim" and int(s.st * 20) % 2 == 0:
            pygame.draw.line(cv, (255, 70, 70), pos, s.pos + s.dir * 700, 3)
        pts = rot_poly(ngon(s.sides), pos, t * 0.4, s.r)
        pygame.draw.polygon(cv, mul(s.color, 0.16) if not hot else (220, 220, 220), pts)
        pygame.draw.polygon(cv, col, pts, 4)
        pts2 = rot_poly(ngon(6), pos, -t * 0.8, s.r * 0.62)
        pygame.draw.polygon(cv, col, pts2, 2)
        for i in range(4):
            a = t * 1.3 + i * math.pi / 2
            q = (int(pos[0] + math.cos(a) * (s.r + 20)), int(pos[1] + math.sin(a) * (s.r + 20)))
            glow(cv, q, 18, mul(s.color, 0.6))
            pygame.draw.circle(cv, col, q, 6)
        pr = int(s.r * 0.28) + int(3 * math.sin(t * 4))
        pygame.draw.circle(cv, (255, 255, 255), pos, pr)
        look = safe_norm(g.player.pos - s.pos) * 6
        pygame.draw.circle(cv, mul(s.color, 0.8), (int(pos[0] + look.x), int(pos[1] + look.y)), max(4, pr // 2))
        if s.poison_t > 0:
            pygame.draw.circle(cv, (110, 255, 80), pos, int(s.r) + 8, 3)


class Player:
    def __init__(s, ch):
        s.ch = ch
        s.pos = V(W / 2, H / 2)
        s.r = ch["r"]
        s.maxhp = s.hp = float(ch["hp"])
        s.speed, s.rate, s.dmg, s.acd = ch["speed"], ch["rate"], ch["dmg"], ch["acd"]
        s.fire_t = s.abil_t = s.invuln = s.shield_t = s.boost_t = 0.0
        s.angle, s.face = -math.pi / 2, V(0, -1)
        s.alive = True
        s.alt = 1
        s.kb = V()
        s.toxic = False
        s.bshield_t = 0.0
        s.pending_up = 0
        s.hl, s.hang = [], 0.0          # помощники: dict(t, cd, pow)
        s.stats, s.timed = {}, []       # постоянные и временные бонусы
        s.absorb = 0.0
        s.compass = set()
        s.slow_t = 0.0

    @property
    def helpers(s):
        return len(s.hl)

    def st(s, k):
        v = s.stats.get(k, 0.0)
        for t in s.timed:
            if t[0] == k:
                v += t[1]
        return v

    def dmg_eff(s):
        return s.dmg * (1 + s.st("dmg"))

    def cd_total(s):
        return max(0.1, s.acd * (1 - min(0.6, s.st("acd_cost"))))

    def helper_pos(s, i):
        n = max(1, len(s.hl))
        a = s.hang + i * math.tau / n
        return s.pos + V(math.cos(a), math.sin(a)) * 48

    def update(s, g, dt):
        inp = g.inp
        mv = inp.move_vector()
        s.fire_t -= dt
        s.abil_t = max(0, s.abil_t - dt * (1 + s.st("cdr")))
        s.invuln = max(0, s.invuln - dt)
        s.shield_t = max(0, s.shield_t - dt)
        s.bshield_t = max(0, s.bshield_t - dt)
        s.boost_t = max(0, s.boost_t - dt)
        s.slow_t = max(0, s.slow_t - dt)
        rf = s.st("regen_flat")
        for t in s.timed:
            t[2] -= dt
        s.timed = [t for t in s.timed if t[2] > 0]
        if rf > 0:
            s.hp = min(s.maxhp, s.hp + rf * dt)
        rg = s.st("regen")
        if rg > 0 and s.hp < s.maxhp and not any(
                e.spawn <= 0 and (e.pos - s.pos).length() < 260 for e in g.enemies):
            s.hp = min(s.maxhp, s.hp + s.maxhp * rg * dt)
        s.pos += (mv * s.speed * (1 + s.st("speed")) * (0.55 if s.slow_t > 0 else 1) + s.kb) * dt
        s.kb *= max(0, 1 - 8 * dt)
        s.pos.x = clamp(s.pos.x, ARENA.left + s.r, ARENA.right - s.r)
        s.pos.y = clamp(s.pos.y, ARENA.top + s.r, ARENA.bottom - s.r)
        if mv.length() > 0.1:
            s.face = mv.normalize()
            if random.random() < 0.6:
                g.fx(s.pos - s.face * s.r, mul(s.ch["color"], 0.8), 1, 40, 0.35, 3)
        if inp.ability_buf > 0 and s.abil_t <= 0:
            inp.ability_buf = 0.0
            g.use_ability()
        tgt, best = None, 1e12
        for e in g.enemies:
            if e.spawn > 0 or e.dead or e.ghost:
                continue
            dd = (e.pos - s.pos).length_squared()
            if dd < best:
                best, tgt = dd, e
        if tgt:
            dv = safe_norm(tgt.pos - s.pos)
            s.angle = math.atan2(dv.y, dv.x)
            if s.fire_t <= 0 and best < (s.ch["range"] * (1 + s.st("aim"))) ** 2:
                s.fire_t = s.rate / (1.6 if s.boost_t > 0 else 1) / (1 + s.st("firerate"))
                g.player_fire(dv)
        else:
            s.angle = math.atan2(s.face.y, s.face.x)

    def draw(s, cv):
        if not s.alive:
            return
        for i, h in enumerate(s.hl):
            hp_ = s.helper_pos(i)
            q = (int(hp_.x), int(hp_.y))
            temp = h["t"] is not None
            glow(cv, q, 22, (60, 120, 90) if temp else (90, 120, 80))
            pygame.draw.polygon(cv, (150, 255, 200) if temp else (255, 210, 130),
                                rot_poly([(1, 0), (0, -.7), (-1, 0), (0, .7)], q, s.hang * 2, 8))
            pygame.draw.circle(cv, (255, 255, 255), q, 2)
        if s.invuln > 0 and int(s.invuln * 20) % 2 == 0:
            return
        pos = (int(s.pos.x), int(s.pos.y))
        col = s.ch["color"]
        glow(cv, pos, 50, mul(col, 0.55))
        n = s.ch["name"]
        if n == "NOVA":
            pts = rot_poly([(18, 0), (-12, -12), (-5, 0), (-12, 12)], pos, s.angle)
        elif n == "BULWARK":
            pts = rot_poly(ngon(6), pos, s.angle, 20)
        else:
            pts = rot_poly([(21, 0), (-4, -9), (-16, -14), (-9, 0), (-16, 14), (-4, 9)], pos, s.angle)
        pygame.draw.polygon(cv, mul(col, 0.25), pts)
        pygame.draw.polygon(cv, col, pts, 3)
        if n == "BULWARK":
            gun = rot_poly([(8, -5), (24, -5), (24, 5), (8, 5)], pos, s.angle)
            pygame.draw.polygon(cv, col, gun)
        pygame.draw.circle(cv, (255, 255, 255), pos, 3)
        if s.shield_t > 0:
            a = 1.0 if s.shield_t > 1 or int(s.shield_t * 10) % 2 else 0.4
            glow(cv, pos, 60, mul(col, 0.5 * a))
            pygame.draw.circle(cv, mul(col, a), pos, 34, 3)
        if s.bshield_t > 0:
            a = 1.0 if s.bshield_t > 2 or int(s.bshield_t * 8) % 2 else 0.35
            gc = (120, 255, 170)
            glow(cv, pos, 56, mul(gc, 0.4 * a))
            pygame.draw.circle(cv, mul(gc, a), pos, 40, 2)
        if s.absorb > 0:
            pygame.draw.circle(cv, (140, 200, 255), pos, 28, 1)
        if s.slow_t > 0:
            pygame.draw.circle(cv, (150, 220, 255), pos, 26, 2)


# ------------------------------------------------------------------- game
class Game:
    def __init__(self):
        self.canvas = pygame.Surface((W, H))
        self.inp = Input()
        self.sv = load_save()
        self.state, self.state_t, self.t = "title", 0.0, 0.0
        self.sel = 0
        self.stars = [[random.random() * W, random.random() * H, random.random() * 1.6 + 0.3] for _ in range(80)]
        self.parts, self.rings, self.floaters, self.toasts = [], [], [], []
        self.shake, self.hurt_t = 0.0, 0.0
        self.bg_cache = {}
        self.player = None
        self.level, self.score, self.coins = 1, 0, 0
        self.combo, self.combo_t = 0, 0.0
        self.enemies, self.pbullets, self.ebullets, self.pickups = [], [], [], []
        self.up_choices = []
        self.shop_bought, self.shop_msg = {}, ["", 0.0]
        self.shop_slots, self.reroll_n = [], 0
        self.up_queue, self.up_total, self.up_num = [], 2, 1
        self.zones = []
        self.slow_t = self.slow_frac = self.blind_t = self.smoke_t = 0.0
        self.is_boss = False
        self.end_state, self.end_timer, self.boom_t = None, 0.0, 0.0
        self.cleared, self.clear_t, self.banner_t = False, 0.0, 0.0
        self.spawned = self.spawn_total = 0
        self.vignette = pygame.Surface((W, H), pygame.SRCALPHA)
        self.set_theme(1)
        self.set_difficulty(int(clamp(self.sv.get("diff", 1), 0, len(DIFFICULTIES) - 1)))

    @property
    def best(self):
        return self.sv.get("bests", {}).get(DIFF["id"], 0)

    def set_difficulty(self, idx):
        global DIFF
        self.diff_idx = idx % len(DIFFICULTIES)
        DIFF = DIFFICULTIES[self.diff_idx]
        self.sv["diff"] = self.diff_idx

    # ---- achievements
    def unlock(self, aid):
        if self.sv["ach"].get(aid):
            return
        self.sv["ach"][aid] = True
        for a in ACHIEVEMENTS:
            if a[0] == aid:
                self.toasts.append([a[1], a[2], 4.0])
        write_save(self.sv)

    def draw_toasts(self, dt):
        if not self.toasts:
            return
        t = self.toasts[0]
        t[2] -= dt
        if t[2] <= 0:
            self.toasts.pop(0)
            return
        k = min(1.0, (4.0 - t[2]) / 0.35, t[2] / 0.35)
        y = H - 20 + (1 - k) * 110
        rect = pygame.Rect(0, 0, 540, 76)
        rect.midbottom = (W // 2, int(y))
        pygame.draw.rect(self.canvas, (30, 26, 8), rect, border_radius=14)
        pygame.draw.rect(self.canvas, (255, 210, 70), rect, 3, border_radius=14)
        text(self.canvas, "ДОСТИЖЕНИЕ ПОЛУЧЕНО", 20, (rect.centerx, rect.y + 17), (255, 210, 70), shadow=False)
        text(self.canvas, t[0], 30, (rect.centerx, rect.y + 48), (255, 255, 255), maxw=500)

    # ---- state / ui helpers
    def go(self, state):
        self.state, self.state_t = state, 0.0
        self.inp.reset()

    def tapped(self, rect):
        return any(rect.collidepoint(t) for t in self.inp.taps)

    def button(self, rect, label, color, size=40):
        cv = self.canvas
        pygame.draw.rect(cv, mul(color, 0.18), rect, border_radius=12)
        pygame.draw.rect(cv, color, rect, 3, border_radius=12)
        text(cv, label, size, rect.center, color, maxw=rect.w - 20)
        return self.state_t > 0.3 and self.tapped(rect)

    def set_theme(self, level):
        th = theme_for(level)
        self.theme = th
        if th not in self.bg_cache:
            bg = pygame.Surface((W, H))
            for y in range(0, H, 3):
                pygame.draw.rect(bg, lerp_col(th[0], th[1], y / H), (0, y, W, 3))
            for x in range(0, W, 60):
                pygame.draw.line(bg, th[2], (x, 0), (x, H))
            for y in range(0, H, 60):
                pygame.draw.line(bg, th[2], (0, y), (W, y))
            self.bg_cache[th] = bg
        self.bg = self.bg_cache[th]

    # ---- fx
    def fx(self, pos, color, n, speed, life, size):
        if len(self.parts) > 700:
            return
        for _ in range(n):
            a = random.random() * math.tau
            sp = random.random() * speed
            lf = life * random.uniform(0.5, 1.0)
            self.parts.append([pos[0], pos[1], math.cos(a) * sp, math.sin(a) * sp, lf, lf, size, color])

    def ring(self, pos, maxr, color, life=0.45, width=4):
        self.rings.append([V(pos), 0.0, maxr, life, life, color, width])

    def floater(self, s, pos, color=(255, 255, 255)):
        self.floaters.append([s, V(pos), 1.2, color])

    # ---- run control
    def start_run(self):
        self.unlock("bored")
        self.player = Player(CHARS[self.sel])
        self.level, self.score, self.coins = 1, 0, 0
        self.combo, self.combo_t = 0, 0.0
        self.shop_bought = {}
        self.slow_t = self.slow_frac = self.blind_t = self.smoke_t = 0.0
        self.start_level()
        self.go("play")

    def start_level(self):
        self.set_theme(self.level)
        self.is_boss = self.level in BOSSES
        self.enemies, self.pbullets, self.ebullets, self.pickups = [], [], [], []
        self.zones = []
        self.parts, self.rings, self.floaters = [], [], []
        self.spawned = 0
        self.spawn_total = 0 if self.is_boss else int(min(48 + 4 * ((self.level - 1) // 10), 10 + int(1.4 * self.level)) * DIFF["cnt"])
        self.cap = int(min(18 + 2 * ((self.level - 1) // 10), int(5 + self.level * 0.6)) * DIFF["cnt"])
        self.spawn_t = 1.8
        self.cleared, self.clear_t = False, 0.0
        self.end_timer, self.end_state, self.boom_t = 0.0, None, 0.0
        self.banner_t = 2.6
        p = self.player
        p.pos = V(W / 2, H * 0.7)
        p.invuln, p.alive = 1.5, True
        p.kb = V()
        for i in range(p.pending_up):
            a = i * math.tau / max(1, p.pending_up) + 0.5
            self.pickups.append(Pickup(p.pos + V(math.cos(a), math.sin(a)) * 90, "hp"))
        p.pending_up = 0
        if self.is_boss:
            self.unlock("who_i_see")
            self.enemies.append(Boss(self))

    def next_level(self):
        p = self.player
        p.hp = min(p.maxhp, p.hp + p.maxhp * 0.25)   # лечение между уровнями
        self.level += 1
        self.start_level()
        self.go("play")

    def level_complete_flow(self):
        """Баффы - после каждого 5-го уровня (два выбора подряд), магазин - после каждого 10-го."""
        write_save(self.sv)
        if self.level % 5 != 0:
            self.after_upgrade()
            return
        k = self.level // 5
        self.up_queue = [2 * k - 1, 2 * k]   # наборы баффов из списка (1-18)
        self.up_total = len(self.up_queue)
        self.next_upgrade_screen()

    def next_upgrade_screen(self):
        p = self.player
        idx = self.up_queue.pop(0)
        self.up_num = self.up_total - len(self.up_queue)
        ch = p.ch["name"]
        cards = []
        for b in BUFFS.get(idx, []):
            name, desc, key, val = buff_view(b, ch)
            cards.append(dict(name=name, desc=desc, color=STAT_COL.get(key, (130, 200, 255)), buff=(key, val), tag=""))
        pool = [u for u in UPGRADES
                if not (u[0] == "TOXIC" and p.toxic)
                and not (u[0] == "OH HELLO" and sum(1 for h in p.hl if h["t"] is None) >= 3)]
        if cards:
            if self.up_num == 1:   # на первом экране добавляем одно особое улучшение
                u = random.choice(pool)
                cards.append(dict(name=u[0], desc=u[1], color=u[2], up=u[0], tag="SPECIAL"))
        else:
            cards = [dict(name=u[0], desc=u[1], color=u[2], up=u[0], tag="") for u in random.sample(pool, 3)]
        self.up_choices = cards
        self.go("upgrade")

    def after_upgrade(self):
        if self.level % 10 == 0 and self.level < 50:
            self.roll_shop()
            self.reroll_n = 0
            self.go("shop")
        else:
            self.next_level()

    def spawn_enemy(self, kind, pos=None, delay=0.7):
        if pos is None:
            for _ in range(20):
                side = random.randint(0, 3)
                if side == 0:
                    pos = V(random.randint(ARENA.left + 30, ARENA.right - 30), ARENA.top + 30)
                elif side == 1:
                    pos = V(random.randint(ARENA.left + 30, ARENA.right - 30), ARENA.bottom - 30)
                elif side == 2:
                    pos = V(ARENA.left + 30, random.randint(ARENA.top + 30, ARENA.bottom - 30))
                else:
                    pos = V(ARENA.right - 30, random.randint(ARENA.top + 30, ARENA.bottom - 30))
                if (pos - self.player.pos).length() > 260:
                    break
        if kind == "swarmer":
            e = None
            for _ in range(4):
                e = Enemy(kind, pos + V(random.uniform(-25, 25), random.uniform(-25, 25)), self.level, delay)
                self.enemies.append(e)
            return e
        e = Enemy(kind, pos, self.level, delay)
        self.enemies.append(e)
        return e

    def enemy_bullet(self, pos, ang, speed, dmg=None, color=None, r=6, slow=False, home=0.0, life=6.0):
        if dmg is None:
            dmg = 10 * (1 + 0.015 * (self.level - 1)) * DIFF["dmg"]
        if self.smoke_t > 0:
            ang += random.uniform(-0.14, 0.14)
        v = V(math.cos(ang), math.sin(ang)) * speed
        b = Bullet(pos, v, dmg, r, life, 0, color or (255, 90, 120), friendly=False)
        b.slow, b.home = slow, home
        self.ebullets.append(b)

    def enemy_ring(self, pos, n, speed, offset=0.0, color=None):
        for i in range(n):
            self.enemy_bullet(pos, offset + i * math.tau / n, speed, None, color)

    def phase_change(self, boss):
        self.ebullets = []
        self.shake = 16
        self.ring(boss.pos, 600, boss.color, 0.8, 8)
        self.fx(boss.pos, boss.color, 60, 400, 0.9, 5)
        self.floater("PHASE %d" % boss.phase, (W / 2, H / 2 - 40), boss.color)

    # ---- player actions
    def heal(self, amount):
        p = self.player
        p.hp = min(p.maxhp, p.hp + amount * (1 + p.st("heal_eff")))

    def roll(self, mult):
        p = self.player
        dm = p.dmg_eff() * mult
        cr = random.random() < p.st("crit") + p.st("accuracy") * 0.5
        if cr:
            dm *= 2.0 + p.st("crit_dmg")
        return dm, cr

    def mk_bullet(self, pos, vel, mult, r, life, pierce, col):
        p = self.player
        dm, cr = self.roll(mult)
        pc = p.st("pierce")
        pierce += int(pc) + (1 if random.random() < pc % 1 else 0)
        b = Bullet(pos, vel * (1 + p.st("bullet_speed")), dm, r + (1 if cr else 0),
                   life * (1 + p.st("bullet_range")), pierce, (255, 240, 120) if cr else col, True, p.toxic)
        b.knock = 1 + p.st("knock")
        return b

    def player_fire(self, d):
        p = self.player
        shots = 1
        if random.random() < p.st("double"):
            shots = 2
        if random.random() < p.st("triple"):
            shots = 3
        for o in (0.0, 0.07, -0.07)[:shots]:
            dd = d if o == 0 else V(d.x * math.cos(o) - d.y * math.sin(o), d.x * math.sin(o) + d.y * math.cos(o))
            self.fire_one(dd)

    def fire_one(self, d):
        p = self.player
        col = lerp_col(p.ch["color"], (110, 255, 80), 0.5) if p.toxic else p.ch["color"]
        a = math.atan2(d.y, d.x)
        n = p.ch["name"]
        if n == "NOVA":
            self.pbullets.append(self.mk_bullet(p.pos + d * 18, d * 640, 1.0, 5, 1.1, 0, col))
        elif n == "BULWARK":
            spread = 0.16 * (1 - min(0.6, p.st("accuracy")))
            for i in range(-2, 3):
                aa = a + i * spread + random.uniform(-0.04, 0.04)
                dv = V(math.cos(aa), math.sin(aa))
                self.pbullets.append(self.mk_bullet(p.pos + d * 20, dv * random.uniform(480, 560), 0.9, 4, 0.38, 0, col))
        else:
            off = V(-d.y, d.x) * 6 * p.alt
            p.alt = -p.alt
            self.pbullets.append(self.mk_bullet(p.pos + d * 16 + off, d * 780, 0.8, 4, 0.9, 1, col))
        self.fx(p.pos + d * 20, col, 2, 120, 0.15, 3)

    def update_helpers(self, dt):
        p = self.player
        if not p.hl:
            return
        p.hang += dt * 2.2
        for h in p.hl:
            if h["t"] is not None:
                h["t"] -= dt
        p.hl = [h for h in p.hl if h["t"] is None or h["t"] > 0]
        for i, h in enumerate(p.hl):
            h["cd"] -= dt
            if h["cd"] > 0:
                continue
            hp_ = p.helper_pos(i)
            tgt, best = None, 520 ** 2
            for e in self.enemies:
                if e.spawn > 0 or e.dead or e.ghost:
                    continue
                d2 = (e.pos - hp_).length_squared()
                if d2 < best:
                    best, tgt = d2, e
            if tgt:
                h["cd"] = 0.7
                dv = safe_norm(tgt.pos - hp_)
                self.pbullets.append(Bullet(hp_, dv * 560, max(0.5, p.dmg_eff() * 0.55 * h["pow"]), 4, 1.0, 0,
                                            (190, 255, 200), True, p.toxic))
            else:
                h["cd"] = 0.15

    def use_ability(self):
        p = self.player
        col = p.ch["color"]
        p.abil_t = p.cd_total()
        n = p.ch["name"]
        ad = 1 + p.st("abil_dmg")
        if n == "NOVA":
            rad = 230 * (1 + p.st("pulse_rad"))
            self.ring(p.pos, rad, col, 0.5, 6)
            self.fx(p.pos, col, 40, 360, 0.6, 4)
            for e in self.enemies:
                if e.spawn <= 0 and (e.pos - p.pos).length() < rad + e.r:
                    self.hit_enemy(e, 6 * p.dmg_eff() * ad, safe_norm(e.pos - p.pos) * 520)
            self.ebullets = [b for b in self.ebullets if (b.pos - p.pos).length() > rad]
            self.shake = 8
        elif n == "BULWARK":
            p.shield_t = 3.5 * (1 + p.st("shield_dur"))
            self.ring(p.pos, 120, col, 0.4, 5)
        else:
            mv = self.inp.move_vector()
            d = mv.normalize() if mv.length() > 0.1 else p.face.copy()
            start = p.pos.copy()
            p.pos += d * 190 * (1 + p.st("blink"))
            p.pos.x = clamp(p.pos.x, ARENA.left + p.r, ARENA.right - p.r)
            p.pos.y = clamp(p.pos.y, ARENA.top + p.r, ARENA.bottom - p.r)
            p.invuln = max(p.invuln, 0.4)
            for i in range(14):
                self.fx(start.lerp(p.pos, i / 13), col, 3, 60, 0.5, 5)
            for e in self.enemies:
                if e.spawn <= 0 and seg_dist(e.pos, start, p.pos) < e.r + 36:
                    self.hit_enemy(e, 4 * p.dmg_eff() * ad, d * 300)
            self.shake = 4

    def apply_upgrade(self, name):
        p = self.player
        if name == "DAMAGE":
            p.dmg *= 1.25
        elif name == "OVERCLOCK":
            p.rate *= 0.8
        elif name == "HULL":
            p.maxhp += 30
            p.hp = min(p.maxhp, p.hp + 30)
        elif name == "THRUSTERS":
            p.speed *= 1.1
        elif name == "QUICK CORE":
            p.acd *= 0.8
        elif name == "REPAIR":
            p.hp = min(p.maxhp, p.hp + p.maxhp * 0.6)
        elif name == "TOXIC":
            p.toxic = True
        elif name == "ALL GOOD":
            p.bshield_t = 10.0 * (1 + p.st("shield_dur"))
        elif name == "UP":
            p.pending_up += 3
        elif name == "OH HELLO":
            p.hl.append(dict(t=None, cd=0.0, pow=1.0))

    def apply_buff(self, key, val):
        p = self.player
        if key == "maxhp_flat":
            p.maxhp += val
            p.hp += val
        else:
            p.stats[key] = p.stats.get(key, 0.0) + val

    def roll_shop(self):
        pool = [(t, i) for t, items in SHOP.items() for i in items]
        self.shop_slots = [dict(tab=t, item=i, sold=False) for t, i in random.sample(pool, 3)]

    def reroll_price(self):
        return 20 + 10 * self.reroll_n

    def shop_price(self, tab, item):
        return int(item[2] * (1 + 0.2 * self.shop_bought.get(tab + item[0], 0)))

    def apply_item(self, eff):
        p = self.player
        k = eff[0]
        if k in ("heal", "heal_pct", "cure") and 10 <= p.hp <= 30:
            self.unlock("still_alive")
        if k == "heal":
            self.heal(eff[1])
        elif k == "heal_pct":
            self.heal(p.maxhp * eff[1])
        elif k == "cure":
            self.heal(10)
        elif k == "cdreset":
            p.abil_t = 0
        elif k == "timed":
            p.timed.append([eff[1], eff[2], eff[3]])
        elif k == "timed2":
            for key in eff[1]:
                p.timed.append([key, eff[2], eff[3]])
        elif k == "absorb":
            p.absorb += eff[1]
        elif k == "slow":
            self.slow_t, self.slow_frac = eff[2], eff[1]
        elif k == "smoke":
            self.smoke_t = eff[1]
        elif k == "blind":
            self.blind_t = eff[1]
        elif k == "stat":
            p.stats[eff[1]] = p.stats.get(eff[1], 0.0) + eff[2]
        elif k == "maxhp_pct":
            add = round(p.maxhp * eff[1])
            p.maxhp += add
            p.hp += add
        elif k == "maxhp_flat":
            p.maxhp += eff[1]
            p.hp = min(p.maxhp, p.hp + eff[1])
        elif k == "whistle":
            p.hl.append(dict(t=eff[1], cd=0.0, pow=eff[2]))
        elif k == "compass":
            p.compass.add(eff[1])
        elif k == "shield_t":
            p.shield_t = max(p.shield_t, eff[1] * (1 + p.st("shield_dur")))
        elif k == "rate_mult":
            p.rate *= eff[1]
        elif k == "dmg_mult":
            p.dmg *= eff[1]

    def shop_buy(self, tab, item):
        price = self.shop_price(tab, item)
        if self.coins < price:
            self.shop_msg = ["Не хватает монет!", 1.5]
            return False
        self.coins -= price
        key = tab + item[0]
        self.shop_bought[key] = self.shop_bought.get(key, 0) + 1
        self.apply_item(item[3])
        self.shop_msg = ["Куплено: " + item[0], 1.2]
        return True

    def draw_compass(self):
        p = self.player
        if not p or not p.alive or not p.compass:
            return
        for kind, col in (("enemy", (255, 90, 90)), ("item", (255, 220, 80)), ("boss", (220, 120, 255))):
            if kind not in p.compass:
                continue
            tgt, best = None, 1e12
            if kind == "item":
                cand = [k.pos for k in self.pickups]
            elif kind == "boss":
                cand = [e.pos for e in self.enemies if e.kind == "boss"]
            else:
                cand = [e.pos for e in self.enemies if e.spawn <= 0 and e.kind != "boss"]
            for c in cand:
                dd = (c - p.pos).length_squared()
                if dd < best:
                    best, tgt = dd, c
            if tgt is None or best < 90 ** 2:
                continue
            d = safe_norm(tgt - p.pos)
            ang = math.atan2(d.y, d.x)
            c0 = p.pos + d * (70 + (8 if kind == "item" else 16 if kind == "boss" else 0))
            pts = rot_poly([(1, 0), (-.7, -.6), (-.7, .6)], (c0.x, c0.y), ang, 9)
            pygame.draw.polygon(self.canvas, col, pts)

    # ---- combat
    def hit_enemy(self, e, dmg, kb=None):
        if e.dead or e.ghost:
            return
        e.hp -= dmg
        e.flash = 0.08
        if kb is not None and e.kind != "boss":
            e.kb += kb
        self.fx(e.pos, e.color, 3, 160, 0.3, 3)
        if e.hp <= 0:
            self.kill_enemy(e)

    def kill_enemy(self, e):
        if e.dead:
            return
        p = self.player
        e.dead, e.hp = True, 0
        self.unlock("first_blood")
        self.sv["kills"] = self.sv.get("kills", 0) + 1
        if self.sv["kills"] > 100:
            self.unlock("rustle")
        self.combo = min(self.combo + 1, 20)
        self.combo_t = 2.2 * (1 + p.st("combo_dur"))
        self.score += int(e.score * (1 + 0.1 * (self.combo - 1)) * DIFF["score"])
        self.fx(e.pos, e.color, int(14 + e.r), 280, 0.7, 4)
        self.ring(e.pos, e.r * 3, e.color, 0.35, 3)
        self.shake = max(self.shake, 3 + e.r * 0.12)
        if e.kind == "splitter":
            for k in (-1, 1):
                self.spawn_enemy("drone", e.pos + V(k * 22, 0), 0.3)
        elif e.kind == "exploder":
            self.enemy_ring(e.pos, 8, 170, 0.0, (255, 150, 60))
        if e.kind == "boss":
            self.ebullets = []
            self.unlock("sweat")
            if self.level == 50:
                self.unlock(DIFF["ach"])
            for o in self.enemies:
                if o is not e and not o.dead:
                    o.dead, o.hp = True, 0
                    self.fx(o.pos, o.color, 16, 260, 0.6, 4)
            for _ in range(12):
                self.pickups.append(Pickup(e.pos + V(random.uniform(-60, 60), random.uniform(-40, 40)), "coin", 3))
            self.end_timer = 3.2
            self.end_state = "win" if self.level == 50 else "miniwin"
            self.shake = 22
            return
        cn = ENEMY[e.kind]["coin"] * DIFF["coin"] * (1 + p.st("coin"))
        for _ in range(int(cn) + (1 if random.random() < cn % 1 else 0)):
            self.pickups.append(Pickup(e.pos + V(random.uniform(-14, 14), random.uniform(-14, 14)), "coin"))
        chance = (0.32 if p.hp < p.maxhp * 0.5 else 0.15) * DIFF["heal"] * (1 + p.st("heal_drop"))
        if random.random() < chance:
            self.pickups.append(Pickup(e.pos, "hp" if random.random() < 0.8 else "rapid"))

    def hurt_player(self, dmg, inv=0.5, src="bullet"):
        p = self.player
        if not p.alive or p.invuln > 0 or p.shield_t > 0:
            return
        if random.random() < min(0.6, p.st("dodge") + p.st("block")):
            p.invuln = 0.25
            self.floater("DODGE", p.pos + V(0, -30), (150, 255, 200))
            return
        red = p.st("armor") + (p.st("armor_bullet") if src == "bullet" else p.st("armor_contact"))
        if any(e.kind == "boss" for e in self.enemies):
            red += p.st("armor_boss")
        dmg *= 1 - min(0.8, red)
        if p.absorb > 0:
            take = min(p.absorb, dmg)
            p.absorb -= take
            dmg -= take
        if dmg <= 0:
            p.invuln = inv
            self.fx(p.pos, (140, 200, 255), 8, 200, 0.4, 3)
            return
        p.hp -= dmg
        p.invuln = inv
        self.shake = max(self.shake, 9)
        self.hurt_t = 0.35
        self.combo = 0
        self.fx(p.pos, (255, 80, 80), 14, 240, 0.5, 4)
        if p.hp <= 0:
            p.alive = False
            self.sv["deaths"] = self.sv.get("deaths", 0) + 1
            if self.sv["deaths"] >= 10:
                self.unlock("maybe_better")
            self.fx(p.pos, p.ch["color"], 70, 420, 1.0, 5)
            self.ring(p.pos, 300, p.ch["color"], 0.8, 8)
            self.shake = 20
            self.end_timer, self.end_state = 1.6, "over"

    # ---- main update
    def update_play(self, dt):
        p = self.player
        self.t += dt
        self.banner_t = max(0, self.banner_t - dt)
        self.combo_t -= dt
        self.shop_msg[1] = max(0, self.shop_msg[1] - dt)
        self.slow_t = max(0, self.slow_t - dt)
        self.blind_t = max(0, self.blind_t - dt)
        self.smoke_t = max(0, self.smoke_t - dt)
        if self.combo_t <= 0:
            self.combo = 0
        if self.inp.pause_pressed:
            self.go("pause")
            return
        for tp in self.inp.taps:
            if (tp - V(PAUSE_POS)).length() < PAUSE_HIT:
                self.go("pause")
                return

        if not self.is_boss and not self.cleared:
            self.spawn_t -= dt
            if self.spawned < self.spawn_total and self.spawn_t <= 0 and len(self.enemies) < self.cap:
                self.spawn_enemy(pick_kind(self.level))
                self.spawned += 1
                self.spawn_t = max(0.3, 1.1 - 0.03 * self.level)

        if p.alive:
            p.update(self, dt)
            self.update_helpers(dt)
        for e in list(self.enemies):
            e.update(self, dt)
            if e.poison_t > 0 and e.spawn <= 0 and not e.dead:
                e.poison_t -= dt
                e.hp -= 1.3 * dt
                if random.random() < 0.15:
                    self.fx(e.pos, (110, 255, 80), 1, 40, 0.4, 3)
                if e.hp <= 0:
                    self.kill_enemy(e)
        es = self.enemies
        for i in range(len(es)):
            a = es[i]
            if a.spawn > 0 or a.kind == "boss":
                continue
            for j in range(i + 1, len(es)):
                b = es[j]
                if b.spawn > 0 or b.kind == "boss":
                    continue
                d = a.pos - b.pos
                l = d.length()
                m = a.r + b.r
                if 0 < l < m:
                    push = d / l * (m - l) * 0.5
                    a.pos += push
                    b.pos -= push

        for b in self.pbullets:
            b.update(dt)
            if not b.alive:
                continue
            for e in self.enemies:
                if e.spawn > 0 or e.dead or e.ghost or id(e) in b.hit:
                    continue
                if (e.pos - b.pos).length_squared() < (e.r + b.r) ** 2:
                    dm = b.dmg
                    if e.kind == "boss":
                        dm *= 1 + p.st("boss_dmg")
                    if (e.pos - p.pos).length() < 170:
                        dm *= 1 + p.st("close_dmg")
                    if self.slow_t > 0:
                        dm *= 1 + p.st("slowed_dmg")
                    self.hit_enemy(e, dm, safe_norm(b.vel) * 120 * b.knock)
                    ar = p.st("area")
                    if ar > 0 and b.friendly:
                        fr = min(1.0, ar * 3)
                        for o in self.enemies:
                            if o is not e and not o.dead and o.spawn <= 0 and (o.pos - e.pos).length() < 60 + o.r:
                                self.hit_enemy(o, dm * fr, None)
                    if b.poison:
                        e.poison_t = 5.0
                    b.hit.add(id(e))
                    self.fx(b.pos, b.color, 2, 120, 0.25, 3)
                    if b.pierce <= 0:
                        b.alive = False
                        break
                    b.pierce -= 1
        for b in self.ebullets:
            if b.home > 0 and p.alive:
                b.vel = safe_norm(safe_norm(b.vel) + safe_norm(p.pos - b.pos) * b.home * dt) * b.vel.length()
            b.update(dt)
            if b.alive and p.alive and (p.pos - b.pos).length_squared() < (p.r + b.r) ** 2:
                b.alive = False
                if p.shield_t > 0 or p.bshield_t > 0:
                    self.fx(b.pos, (120, 255, 170), 5, 160, 0.3, 3)
                else:
                    self.hurt_player(b.dmg, 0.5)
                    if b.slow:
                        p.slow_t = 2.0
        self.pbullets = [b for b in self.pbullets if b.alive]
        self.ebullets = [b for b in self.ebullets if b.alive]

        if p.alive:
            for e in list(self.enemies):
                if e.spawn > 0 or e.dead or e.ghost:
                    continue
                if (e.pos - p.pos).length() < e.r + p.r - 3:
                    away = safe_norm(p.pos - e.pos)
                    if p.shield_t > 0:
                        if e.shield_cd <= 0:
                            e.shield_cd = 0.3
                            self.hit_enemy(e, 3 * p.dmg_eff() * (1 + p.st("abil_dmg")), -away * 420)
                    elif p.invuln <= 0:
                        self.hurt_player(e.dmg, 0.9, "contact")
                        p.kb += away * 520 * (1 - min(0.8, p.st("knock_res")))
                        if e.kind != "boss":
                            e.kb -= away * 300
                        if e.kind == "exploder":
                            self.kill_enemy(e)
        self.enemies = [e for e in self.enemies if not e.dead]

        flying = self.cleared or self.end_state in ("win", "miniwin")
        for pk in self.pickups:
            pk.life -= dt
            if p.alive:
                dv = p.pos - pk.pos
                dl = dv.length()
                pr = 1 + p.st("pickup")
                ps = 1 + p.st("pickup_speed")
                if pk.kind == "coin":
                    if flying:
                        pk.pos += safe_norm(dv) * 620 * dt
                        pk.life = max(pk.life, 1.0)
                    elif dl < 200 * pr:
                        pk.pos += safe_norm(dv) * 340 * ps * dt
                elif dl < 120 * pr:
                    pk.pos += safe_norm(dv) * 260 * ps * dt
                if dl < p.r + 14:
                    pk.life = 0
                    if pk.kind == "coin":
                        self.coins += pk.val
                    elif pk.kind == "hp":
                        if 10 <= p.hp <= 30:
                            self.unlock("still_alive")
                        self.heal(p.maxhp * 0.2)
                        self.floater("+HP", p.pos + V(0, -30), (80, 255, 130))
                    else:
                        p.boost_t = 8
                        self.floater("RAPID FIRE", p.pos + V(0, -30), (255, 230, 70))
                    if pk.kind != "coin":
                        self.fx(p.pos, (255, 255, 255), 12, 200, 0.4, 3)
        self.pickups = [k for k in self.pickups if k.life > 0]

        for z in self.zones:
            z["t"] -= dt
            if z["t"] <= 0 and not z.get("done"):
                z["done"] = True
                self.ring(z["pos"], z["r"] * 1.3, (255, 120, 80), 0.3, 5)
                self.fx(z["pos"], (255, 150, 90), 24, 300, 0.5, 4)
                self.shake = max(self.shake, 6)
                if p.alive and (p.pos - z["pos"]).length() < z["r"] + p.r:
                    self.hurt_player(z["dmg"], 0.6)
        self.zones = [z for z in self.zones if not z.get("done")]

        if not self.is_boss and not self.cleared and self.spawned >= self.spawn_total and not self.enemies:
            self.cleared, self.clear_t = True, 2.0
            self.score += self.level * 100
            if self.level >= 3:
                self.unlock("time_flies")
            self.floater("SECTOR CLEARED  +%d" % (self.level * 100), (W / 2, H / 2 - 40), (255, 255, 255))
        if self.cleared:
            self.clear_t -= dt
            if self.clear_t <= 0:
                self.level_complete_flow()
                return
        if self.end_state:
            self.end_timer -= dt
            if self.end_state in ("win", "miniwin"):
                self.boom_t -= dt
                if self.boom_t <= 0:
                    self.boom_t = 0.12
                    pos = (random.randint(150, W - 150), random.randint(60, 300))
                    self.fx(pos, random.choice([(255, 90, 120), (255, 220, 90), (90, 220, 255)]), 26, 320, 0.8, 5)
                    self.shake = max(self.shake, 8)
            if self.end_timer <= 0:
                st = self.end_state
                self.end_state = None
                if st == "miniwin":
                    self.score += self.level * 100
                    self.level_complete_flow()
                    return
                self.sv.setdefault("bests", {})[DIFF["id"]] = max(self.best, self.score)
                write_save(self.sv)
                self.go("win" if st == "win" else "over")

    def update_fx(self, dt):
        for q in self.parts:
            q[0] += q[2] * dt
            q[1] += q[3] * dt
            q[2] *= 1 - 2.0 * dt
            q[3] *= 1 - 2.0 * dt
            q[4] -= dt
        self.parts = [q for q in self.parts if q[4] > 0]
        for r in self.rings:
            r[3] -= dt
            r[1] = r[2] * (1 - r[3] / r[4])
        self.rings = [r for r in self.rings if r[3] > 0]
        for f in self.floaters:
            f[2] -= dt
            f[1].y -= 25 * dt
        self.floaters = [f for f in self.floaters if f[2] > 0]
        self.shake = max(0, self.shake - 40 * dt)
        self.hurt_t = max(0, self.hurt_t - dt)
        for s in self.stars:
            s[1] += s[2] * 12 * dt
            if s[1] > H:
                s[0], s[1] = random.random() * W, 0

    # ---- drawing
    def draw_world(self):
        cv = self.canvas
        cv.blit(self.bg, (0, 0))
        for s in self.stars:
            c = int(60 + s[2] * 60)
            cv.fill((c, c, c + 20), (int(s[0]), int(s[1]), 2, 2))
        acc = self.theme[3]
        pulse = 0.6 + 0.2 * math.sin(self.t * 3)
        pygame.draw.rect(cv, mul(acc, pulse), ARENA, 3, border_radius=8)
        for pk in self.pickups:
            pk.draw(cv)
        for z in self.zones:
            k = 1 - z["t"] / z["tot"]
            c = (int(z["pos"].x), int(z["pos"].y))
            pygame.draw.circle(cv, (255, 70, 70), c, z["r"], 3)
            pygame.draw.circle(cv, mul((255, 70, 70), 0.25 + 0.5 * k), c, max(2, int(z["r"] * k)))
        for r in self.rings:
            a = r[3] / r[4]
            if r[1] > 2:
                pygame.draw.circle(cv, mul(r[5], a), (int(r[0].x), int(r[0].y)), int(r[1]), max(1, int(r[6] * a)))
        for e in self.enemies:
            e.draw(self, cv)
        for b in self.ebullets:
            b.draw(cv)
        for b in self.pbullets:
            b.draw(cv)
        if self.player:
            self.player.draw(cv)
            self.draw_compass()
        for q in self.parts:
            k = q[4] / q[5]
            pygame.draw.circle(cv, mul(q[7], 0.4 + 0.6 * k), (int(q[0]), int(q[1])), max(1, int(q[6] * k)))
        for f in self.floaters:
            text(cv, f[0], 38, f[1], f[3])

    def draw_hud(self):
        cv, p = self.canvas, self.player
        bar = pygame.Rect(26, 24, 230, 18)
        pygame.draw.rect(cv, (20, 24, 36), bar, border_radius=6)
        frac = clamp(p.hp / p.maxhp, 0, 1)
        col = lerp_col((255, 60, 60), (80, 255, 130), frac)
        pygame.draw.rect(cv, col, (bar.x, bar.y, int(bar.w * frac), bar.h), border_radius=6)
        pygame.draw.rect(cv, (200, 210, 230), bar, 2, border_radius=6)
        text(cv, "%d / %d" % (max(0, p.hp), p.maxhp), 22, bar.center, (255, 255, 255))
        text(cv, p.ch["name"], 24, (26, 56), p.ch["color"], "midleft")
        pygame.draw.circle(cv, (255, 210, 60), (34, 80), 8)
        pygame.draw.circle(cv, (255, 245, 170), (34, 80), 8, 2)
        text(cv, "%d" % self.coins, 26, (48, 80), (255, 220, 90), "midleft")
        yy = 102
        if p.boost_t > 0:
            text(cv, "RAPID %.0f" % p.boost_t, 20, (26, yy), (255, 230, 70), "midleft")
            yy += 20
        if p.bshield_t > 0:
            text(cv, "BULLET SHIELD %.0f" % p.bshield_t, 20, (26, yy), (120, 255, 170), "midleft")
            yy += 20
        if p.shield_t > 0 and p.ch["name"] != "BULWARK":
            text(cv, "SHIELD %.0f" % p.shield_t, 20, (26, yy), (100, 200, 255), "midleft")
            yy += 20
        if p.absorb > 0:
            text(cv, "ABSORB %d" % p.absorb, 20, (26, yy), (140, 200, 255), "midleft")
        left = (self.spawn_total - self.spawned) + len(self.enemies)
        text(cv, "SECTOR %d/50" % self.level, 30, (W / 2, 30), self.theme[3])
        if not self.is_boss:
            text(cv, "enemies: %d" % max(0, left), 22, (W / 2, 54), (200, 210, 230))
        text(cv, "%d" % self.score, 36, (W - 84, 30), (255, 255, 255), "midright")
        if self.combo > 1:
            text(cv, "x%d COMBO" % self.combo, 24, (W - 84, 58), (255, 220, 80), "midright")
        text(cv, DIFF["name"], 20, (W - 84, 82 if self.combo > 1 else 62), DIFF["color"], "midright")
        pygame.draw.circle(cv, (20, 24, 36), PAUSE_POS, 28)
        pygame.draw.circle(cv, (200, 210, 230), PAUSE_POS, 28, 2)
        pygame.draw.rect(cv, (220, 230, 245), (PAUSE_POS[0] - 9, PAUSE_POS[1] - 11, 6, 22))
        pygame.draw.rect(cv, (220, 230, 245), (PAUSE_POS[0] + 3, PAUSE_POS[1] - 11, 6, 22))
        for e in self.enemies:
            if e.kind == "boss":
                bw = 520
                x = W / 2 - bw / 2
                pygame.draw.rect(cv, mul(e.color, 0.2), (x, 70, bw, 16), border_radius=6)
                pygame.draw.rect(cv, e.color, (x, 70, bw * clamp(e.hp / e.maxhp, 0, 1), 16), border_radius=6)
                pygame.draw.rect(cv, (255, 255, 255), (x, 70, bw, 16), 2, border_radius=6)
                text(cv, e.name, 24, (W / 2, 100), lerp_col(e.color, (255, 255, 255), 0.4))
        c = p.ch["color"]
        ready = p.abil_t <= 0
        pygame.draw.circle(cv, (16, 20, 34), ABILITY_POS, 52)
        if ready:
            glow(cv, ABILITY_POS, 80, mul(c, 0.35 + 0.15 * math.sin(self.t * 6)))
            pygame.draw.circle(cv, c, ABILITY_POS, 52, 4)
            text(cv, p.ch["ability"], 26, ABILITY_POS, c)
        else:
            pygame.draw.circle(cv, mul(c, 0.3), ABILITY_POS, 52, 3)
            rc = pygame.Rect(0, 0, 104, 104)
            rc.center = ABILITY_POS
            fr = 1 - p.abil_t / p.cd_total()
            pygame.draw.arc(cv, c, rc, math.pi / 2, math.pi / 2 + math.tau * fr, 6)
            text(cv, "%.1f" % p.abil_t, 30, ABILITY_POS, mul(c, 0.7))
        if self.inp.ability_buf > 0 and not ready:  # нажали, но ещё перезаряжается
            pygame.draw.circle(cv, (255, 90, 90), ABILITY_POS, 58, 3)
        if not self.inp.touch:
            text(cv, "SPACE", 18, (ABILITY_POS[0], ABILITY_POS[1] + 70), (150, 160, 180))
        if self.inp.joy_id in self.inp.ptr:
            o = self.inp.joy_origin
            d = self.inp.ptr[self.inp.joy_id] - o
            if d.length() > 60:
                d.scale_to_length(60)
            pygame.draw.circle(cv, (120, 140, 180), (int(o.x), int(o.y)), 62, 2)
            glow(cv, (int(o.x + d.x), int(o.y + d.y)), 40, (60, 80, 120))
            pygame.draw.circle(cv, (200, 220, 255), (int(o.x + d.x), int(o.y + d.y)), 24)
        elif self.inp.touch or self.level == 1:
            pygame.draw.circle(cv, (70, 85, 115), (130, H - 110), 60, 2)
            text(cv, "MOVE", 22, (130, H - 110), (100, 115, 145))
        if self.banner_t > 0:
            a = clamp(self.banner_t / 0.6, 0, 1) if self.banner_t < 0.6 else 1
            if self.is_boss:
                col = BOSSES[self.level]["color"]
                text(cv, "WARNING", 90, (W / 2, H / 2 - 60), mul(col, a))
                text(cv, level_name(self.level), 40, (W / 2, H / 2 + 10), mul((255, 255, 255), a))
            else:
                text(cv, "SECTOR %d" % self.level, 80, (W / 2, H / 2 - 60), mul(self.theme[3], a))
                text(cv, level_name(self.level).upper(), 38, (W / 2, H / 2 + 5), mul((255, 255, 255), a))
                if self.level in NEW_ENEMIES:
                    text(cv, "NEW ENEMIES: " + ", ".join(NEW_ENEMIES[self.level]), 28, (W / 2, H / 2 + 50),
                         mul((255, 220, 80), a))
        if self.hurt_t > 0:
            self.vignette.fill((255, 0, 0, int(110 * self.hurt_t / 0.35)))
            self.canvas.blit(self.vignette, (0, 0))

    def present(self):
        ox = oy = 0
        if self.shake > 0:
            ox = random.randint(-1, 1) * int(self.shake)
            oy = random.randint(-1, 1) * int(self.shake)
        screen.fill((0, 0, 0))
        screen.blit(self.canvas, (ox, oy))

    def dim(self, a=170):
        ov = pygame.Surface((W, H), pygame.SRCALPHA)
        ov.fill((0, 0, 10, a))
        self.canvas.blit(ov, (0, 0))

    # ---- screens
    def screen_title(self, dt):
        cv = self.canvas
        self.set_theme(1)
        cv.blit(self.bg, (0, 0))
        for s in self.stars:
            cv.fill((120, 140, 200), (int(s[0]), int(s[1]), 2, 2))
        if random.random() < 0.3:
            self.fx((random.randint(0, W), H + 5), (0, 200, 255), 1, 5, 2.0, 3)
            self.parts[-1][3] = -80
        for q in self.parts:
            pygame.draw.circle(cv, mul(q[7], 0.5), (int(q[0]), int(q[1])), 2)
        y = 130 + math.sin(self.t * 2) * 6
        for off, col in (((-4, 0), (255, 60, 210)), ((4, 0), (0, 230, 255))):
            text(cv, "NEON RIFT", 130, (W / 2 + off[0], y + off[1]), col, shadow=False)
        text(cv, "NEON RIFT", 130, (W / 2, y), (255, 255, 255), shadow=False)
        text(cv, "50 SECTORS  -  3 PILOTS  -  5 BOSSES", 32, (W / 2, 215), (170, 190, 230))
        if self.button(pygame.Rect(W // 2 - 160, 265, 320, 70), "PLAY", (80, 255, 140), 52) \
                or (self.state_t > 0.3 and pygame.K_RETURN in self.inp.keys):
            self.unlock("came")
            self.go("select")
            return
        n = sum(1 for a in ACHIEVEMENTS if self.sv["ach"].get(a[0]))
        if self.button(pygame.Rect(W // 2 - 160, 355, 320, 58), "ACHIEVEMENTS %d/%d" % (n, len(ACHIEVEMENTS)),
                       (255, 210, 70), 32):
            self.go("achievements")
            return
        text(cv, "Left side: move   |   Right button: ability   |   Auto-aim", 24, (W / 2, 450), (130, 145, 175))
        text(cv, "PC: WASD / arrows + SPACE", 22, (W / 2, 480), (100, 115, 145))
        if self.best:
            text(cv, "BEST (%s): %d" % (DIFF["name"], self.best), 28, (W / 2, 515), (255, 220, 80))

    def screen_achievements(self, dt):
        cv = self.canvas
        self.set_theme(1)
        cv.blit(self.bg, (0, 0))
        n = sum(1 for a in ACHIEVEMENTS if self.sv["ach"].get(a[0]))
        text(cv, "ACHIEVEMENTS  %d/%d" % (n, len(ACHIEVEMENTS)), 46, (W / 2, 40), (255, 210, 70))
        rows = (len(ACHIEVEMENTS) + 1) // 2
        for i, (aid, name, desc) in enumerate(ACHIEVEMENTS):
            col_i, row = i // rows, i % rows
            rect = pygame.Rect(18 + col_i * 470, 80 + row * 52, 454, 47)
            got = self.sv["ach"].get(aid)
            gold = (255, 210, 70)
            pygame.draw.rect(cv, (40, 34, 10) if got else (16, 20, 32), rect, border_radius=10)
            pygame.draw.rect(cv, gold if got else (70, 80, 100), rect, 2, border_radius=10)
            ic = (rect.x + 26, rect.centery)
            pygame.draw.circle(cv, gold if got else (60, 70, 90), ic, 14, 0 if got else 3)
            if got:
                pygame.draw.lines(cv, (30, 24, 0), False, [(ic[0] - 6, ic[1]), (ic[0] - 1, ic[1] + 6), (ic[0] + 7, ic[1] - 6)], 3)
            else:
                text(cv, "?", 22, ic, (90, 100, 125), shadow=False)
            text(cv, name, 22, (rect.x + 50, rect.y + 15), (255, 255, 255) if got else (150, 160, 185),
                 "midleft", maxw=rect.w - 62)
            extra = ""
            if aid == "maybe_better" and not got:
                extra = "  (%d/10)" % min(10, self.sv.get("deaths", 0))
            if aid == "rustle" and not got:
                extra = "  (%d/101)" % min(101, self.sv.get("kills", 0))
            text(cv, desc + extra, 16, (rect.x + 50, rect.y + 35), (230, 215, 150) if got else (110, 120, 145),
                 "midleft", False, maxw=rect.w - 62)
        if self.button(pygame.Rect(18, 12, 100, 44), "BACK", (160, 170, 200), 28):
            self.go("title")

    def screen_select(self, dt):
        cv = self.canvas
        self.set_theme(1)
        cv.blit(self.bg, (0, 0))
        text(cv, "CHOOSE YOUR PILOT", 52, (W / 2, 46), (255, 255, 255))
        for i, ch in enumerate(CHARS):
            cx = W / 2 + (i - 1) * 305
            rect = pygame.Rect(int(cx - 140), 84, 280, 340)
            sel = i == self.sel
            col = ch["color"]
            pygame.draw.rect(cv, mul(col, 0.22 if sel else 0.08), rect, border_radius=16)
            pygame.draw.rect(cv, col if sel else mul(col, 0.4), rect, 4 if sel else 2, border_radius=16)
            if sel:
                glow(cv, rect.center, 190, mul(col, 0.25))
            pos = (int(cx), 160)
            ang = self.t * 0.8
            n = ch["name"]
            if n == "NOVA":
                pts = rot_poly([(18, 0), (-12, -12), (-5, 0), (-12, 12)], pos, ang, 1.9)
            elif n == "BULWARK":
                pts = rot_poly(ngon(6), pos, ang, 36)
            else:
                pts = rot_poly([(21, 0), (-4, -9), (-16, -14), (-9, 0), (-16, 14), (-4, 9)], pos, ang, 1.9)
            glow(cv, pos, 70, mul(col, 0.5))
            pygame.draw.polygon(cv, mul(col, 0.3), pts)
            pygame.draw.polygon(cv, col, pts, 3)
            text(cv, n, 40, (cx, 222), col)
            text(cv, ch["role"], 22, (cx, 246), (190, 200, 220))
            for k, (lab, val) in enumerate(zip(("HEALTH", "SPEED", "POWER", "RANGE"), ch["stats"])):
                yy = 272 + k * 22
                text(cv, lab, 18, (cx - 120, yy), (150, 160, 185), "midleft", False)
                pygame.draw.rect(cv, (30, 36, 52), (cx - 50, yy - 6, 160, 12), border_radius=4)
                pygame.draw.rect(cv, col, (cx - 50, yy - 6, 160 * val, 12), border_radius=4)
            for k, line in enumerate(ch["desc"]):
                text(cv, line, 19, (cx, 370 + k * 20), (210, 220, 240) if k else col, shadow=False)
            if self.state_t > 0.3 and self.tapped(rect):
                if self.sel == i:
                    self.start_run()
                    return
                self.sel = i
        dc = DIFF["color"]
        if self.button(pygame.Rect(24, 450, 56, 62), "<", dc, 44):
            self.set_difficulty(self.diff_idx - 1)
        if self.button(pygame.Rect(298, 450, 56, 62), ">", dc, 44):
            self.set_difficulty(self.diff_idx + 1)
        text(cv, "DIFFICULTY", 20, (189, 464), (170, 180, 205))
        text(cv, DIFF["name"], 34, (189, 492), dc, maxw=200)
        if self.button(pygame.Rect(W // 2 - 110, 450, 240, 62), "START", CHARS[self.sel]["color"], 46):
            self.start_run()
            return
        if self.button(pygame.Rect(24, 24, 110, 46), "BACK", (160, 170, 200), 30):
            self.go("title")

    def screen_upgrade(self, dt):
        cv = self.canvas
        self.draw_world()
        self.dim(190)
        text(cv, "SECTOR %d CLEARED" % self.level, 50, (W / 2, 52), (255, 255, 255))
        text(cv, "Choose an upgrade  (%d/%d)" % (self.up_num, self.up_total), 28, (W / 2, 96), (180, 195, 225))
        n = len(self.up_choices)
        cw, gap = (270, 30) if n <= 3 else (176, 10)
        x0 = (W - (n * cw + (n - 1) * gap)) / 2
        small = n > 3
        for i, c in enumerate(self.up_choices):
            col = c["color"]
            rect = pygame.Rect(int(x0 + i * (cw + gap)), 130, cw, 330)
            pygame.draw.rect(cv, mul(col, 0.18), rect, border_radius=16)
            pygame.draw.rect(cv, col, rect, 3, border_radius=16)
            cy = rect.y + (62 if small else 85)
            glow(cv, (rect.centerx, cy), 60, mul(col, 0.4))
            pygame.draw.circle(cv, col, (rect.centerx, cy), 30 if small else 34, 4)
            text(cv, str(i + 1), 40, (rect.centerx, cy), col)
            text(cv, c["name"], 26 if small else 36, (rect.centerx, rect.y + (122 if small else 150)), col,
                 maxw=cw - 14)
            for k, line in enumerate(textwrap.wrap(c["desc"], 15 if small else 24)):
                text(cv, line, 19 if small else 22, (rect.centerx, rect.y + (160 if small else 190) + k * (22 if small else 24)),
                     (220, 228, 245))
            if c["tag"]:
                text(cv, c["tag"], 18, (rect.centerx, rect.bottom - 18), (255, 210, 70), shadow=False)
            if self.state_t > 0.35 and self.tapped(rect):
                self.unlock("stronger")
                if "buff" in c:
                    self.apply_buff(*c["buff"])
                else:
                    self.apply_upgrade(c["up"])
                if self.up_queue:
                    self.next_upgrade_screen()
                else:
                    self.after_upgrade()
                return

    def draw_shop_icon(self, tab, c, col):
        x, y = c
        cv = self.canvas
        if tab == "cons":
            pygame.draw.rect(cv, col, (x - 12, y - 6, 24, 28), 4, border_radius=6)
            pygame.draw.rect(cv, col, (x - 5, y - 20, 10, 14), 4)
        elif tab == "weap":
            pygame.draw.rect(cv, col, (x - 8, y - 4, 16, 28), 4, border_radius=3)
            pygame.draw.polygon(cv, col, [(x - 8, y - 4), (x, y - 24), (x + 8, y - 4)], 4)
        elif tab == "armor":
            pygame.draw.polygon(cv, col, [(x - 20, y - 18), (x + 20, y - 18), (x + 20, y + 4), (x, y + 24),
                                          (x - 20, y + 4)], 4)
        elif tab == "tools":
            pygame.draw.circle(cv, col, (x, y + 2), 18, 4)
            pygame.draw.line(cv, col, (x, y - 16), (x, y - 26), 4)
        else:
            pygame.draw.polygon(cv, col, [(x + math.cos(i * math.tau / 5 - 1.57) * 22,
                                           y + math.sin(i * math.tau / 5 - 1.57) * 22) for i in range(5)], 4)

    def screen_shop(self, dt):
        cv = self.canvas
        self.draw_world()
        self.dim(205)
        p = self.player
        text(cv, "МАГАЗИН", 50, (30, 40), (255, 210, 70), "midleft")
        text(cv, "HP %d/%d" % (p.hp, p.maxhp), 24, (260, 40), (200, 215, 235), "midleft")
        pygame.draw.circle(cv, (255, 210, 60), (W - 150, 40), 13)
        pygame.draw.circle(cv, (255, 245, 170), (W - 150, 40), 13, 2)
        text(cv, "%d" % self.coins, 42, (W - 130, 40), (255, 220, 90), "midleft")
        labels = {t[1]: (t[0], t[2]) for t in SHOP_TABS}
        for i, slot in enumerate(self.shop_slots):
            tab, item = slot["tab"], slot["item"]
            lab, col = labels[tab]
            rect = pygame.Rect(30 + i * 308, 90, 290, 300)
            price = self.shop_price(tab, item)
            can = self.coins >= price and not slot["sold"]
            pygame.draw.rect(cv, mul(col, 0.14), rect, border_radius=16)
            pygame.draw.rect(cv, col if can else mul(col, 0.4), rect, 3, border_radius=16)
            glow(cv, (rect.centerx, rect.y + 62), 55, mul(col, 0.3))
            self.draw_shop_icon(tab, (rect.centerx, rect.y + 62), col)
            text(cv, lab, 18, (rect.centerx, rect.y + 108), mul(col, 0.8), shadow=False)
            text(cv, item[0], 30, (rect.centerx, rect.y + 138), (255, 255, 255), maxw=rect.w - 24)
            for k, line in enumerate(textwrap.wrap(item[1], 26)[:3]):
                text(cv, line, 21, (rect.centerx, rect.y + 172 + k * 24), (210, 220, 240))
            if slot["sold"]:
                text(cv, "ПРОДАНО", 38, (rect.centerx, rect.bottom - 34), (150, 160, 180))
            else:
                pygame.draw.circle(cv, (255, 210, 60), (rect.centerx - 34, rect.bottom - 34), 11)
                text(cv, "%d" % price, 38, (rect.centerx - 16, rect.bottom - 34),
                     (255, 220, 90) if can else (150, 120, 80), "midleft")
            if self.state_t > 0.35 and not slot["sold"] and self.tapped(rect):
                if self.shop_buy(tab, item):
                    slot["sold"] = True
        rp = self.reroll_price()
        if self.button(pygame.Rect(30, 420, 330, 70), "ОБНОВИТЬ ТОВАР  %d" % rp,
                       (120, 200, 255) if self.coins >= rp else (90, 100, 125), 30):
            if self.coins >= rp:
                self.coins -= rp
                self.reroll_n += 1
                self.roll_shop()
                self.shop_msg = ["Товар обновлён!", 1.2]
            else:
                self.shop_msg = ["Не хватает монет!", 1.5]
        if self.shop_msg[1] > 0:
            text(cv, self.shop_msg[0], 30, (W / 2 + 10, 505), (255, 255, 255), maxw=440)
        if self.button(pygame.Rect(W - 290, 420, 260, 70), "CONTINUE", (80, 255, 140), 40):
            self.next_level()

    def screen_end(self, win):
        cv = self.canvas
        self.draw_world()
        self.dim(200)
        if win:
            text(cv, "VICTORY", 120, (W / 2, 120), (255, 230, 90))
            text(cv, "THE OVERMIND HAS FALLEN", 36, (W / 2, 190), (255, 255, 255))
            text(cv, "%s CLEARED" % DIFF["name"], 30, (W / 2, 225), DIFF["color"])
        else:
            text(cv, "GAME OVER", 110, (W / 2, 120), (255, 80, 100))
            text(cv, "Reached sector %d" % self.level, 36, (W / 2, 190), (255, 255, 255))
            text(cv, DIFF["name"], 28, (W / 2, 225), DIFF["color"])
        text(cv, "SCORE  %d" % self.score, 52, (W / 2, 260), (255, 255, 255))
        text(cv, "BEST (%s)  %d" % (DIFF["name"], self.best), 30, (W / 2, 305), (255, 220, 80))
        if self.button(pygame.Rect(W // 2 - 270, 360, 250, 70), "RETRY", (80, 255, 140), 46):
            self.start_run()
        elif self.button(pygame.Rect(W // 2 + 20, 360, 250, 70), "MENU", (160, 170, 200), 46):
            self.go("select")

    def screen_pause(self):
        cv = self.canvas
        self.draw_world()
        self.draw_hud()
        self.dim(190)
        text(cv, "PAUSED", 100, (W / 2, 140), (255, 255, 255))
        text(cv, "Difficulty: " + DIFF["name"], 28, (W / 2, 200), DIFF["color"])
        if self.button(pygame.Rect(W // 2 - 140, 230, 280, 66), "RESUME", (80, 255, 140), 44) or \
                (self.inp.pause_pressed and self.state_t > 0.3):
            self.go("play")
        elif self.button(pygame.Rect(W // 2 - 140, 320, 280, 66), "QUIT TO MENU", (255, 120, 120), 36):
            write_save(self.sv)
            self.go("select")

    # ---- frame dispatch
    def frame(self, dt):
        self.state_t += dt
        st = self.state
        if st in ("title", "select", "achievements"):
            self.t += dt
            self.update_fx(dt)
            getattr(self, "screen_" + st)(dt)
        elif st == "play":
            self.update_play(dt)
            self.update_fx(dt)
            if self.state == "play":
                self.draw_world()
                self.draw_hud()
        elif st in ("upgrade", "shop"):
            self.t += dt
            self.shop_msg[1] = max(0, self.shop_msg[1] - dt)
            self.update_fx(dt)
            getattr(self, "screen_" + st)(dt)
        elif st == "pause":
            self.screen_pause()
        elif st == "over":
            self.update_fx(dt)
            self.screen_end(False)
        elif st == "win":
            self.update_fx(dt)
            self.screen_end(True)
        self.draw_toasts(dt)
        self.present()


async def main():
    game = Game()
    clock = pygame.time.Clock()
    running = True
    while running:
        dt = min(clock.tick(FPS) / 1000.0, 1 / 30)
        for e in pygame.event.get():
            if e.type == pygame.QUIT:
                running = False
            game.inp.handle(e)
        game.frame(dt)
        pygame.display.flip()
        game.inp.end_frame(dt)
        await asyncio.sleep(0)
    write_save(game.sv)
    pygame.quit()


if __name__ == "__main__":
    asyncio.run(main())
