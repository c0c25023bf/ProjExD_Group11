import math
import os
import sys
import pygame as pg

WIDTH = 1200  # ゲームウィンドウの幅
HEIGHT = 900  # ゲームウィンドウの高さ
FPS = 50  # 1秒あたりのフレーム数
os.chdir(os.path.dirname(os.path.abspath(__file__)))

# ============================================================
# 座標系は2種類ある
#   ワールド座標 (x, z)：x は画面の右方向，z は画面の奥方向（W で奥，D で右）．y は高さ
#   レーン座標 (u, v)：u はレーンに沿った距離（0 が自陣，STAGE_LEN が敵陣），
#                      v はレーンを横切る距離（0 が道の中央）
#   レーンは画面の左下（自陣）から右上（敵陣）へ斜めに伸びている
#   変換には lane_to_world() と world_to_lane() を使う
# ============================================================
LANE_ANGLE = math.radians(45)  # ワールド座標の x 軸から見たレーンの向き
STAGE_LEN = 6000  # レーンの長さ
STAGE_HALF = 450  # ステージの幅の半分（v は -STAGE_HALF〜STAGE_HALF）
LANE_HALF = 150  # 道幅の半分（v が -LANE_HALF〜LANE_HALF の範囲が道）
TILE = 100  # 地面タイル1枚の大きさ

# --- ステージの配置（すべてレーン座標） ---
BASE_LEN = 400  # 陣地の長さ（u < BASE_LEN が自陣，u > STAGE_LEN - BASE_LEN が敵陣）
ALLY_TOWERS = [
    650,
    1450,
    2250,
]  # 自陣タワーの u 座標（v は 0）．自陣に近い順
ENEMY_TOWERS = [
    STAGE_LEN - u for u in ALLY_TOWERS
]  # 敵陣タワーの u 座標．敵陣に近い順（最初に攻めるのは末尾）
BUSHES = [  # ブッシュ（茂み）の範囲 (u0, v0, u1, v1)．見た目と一致するようタイルの境目に合わせる
    (1700, 150, 2000, 350),
    (2600, -350, 2900, -150),
    (3100, 150, 3400, 350),
    (4000, -350, 4300, -150),
]

# --- 陣営とチャンピオンの復活 ---
TEAM_COLORS = {"ally": (80, 200, 255), "enemy": (255, 90, 90)}  # 陣営と色の辞書
PLAYER_ATTACK_ANGLE = 60  # プレイヤーの通常攻撃が届く，向いている方向からの角度（左右それぞれ，度）
RESPAWN_BASE = 5  # 復活までの基本の待ち時間（秒）
RESPAWN_PER_DEATH = 2  # 死亡回数が1回増えるごとに延びる時間（秒）
RESPAWN_PER_MINUTE = 1  # 試合が1分経過するごとに延びる時間（秒）
RESPAWN_MAX = 40  # 待ち時間の上限（秒）
CPU_RETREAT_HP = 0.3  # HPがこの割合を下回ると，撤退する
CPU_RETURN_HP = 0.9 # HPがこの割合まで回復すると，前線に戻る
CPU_SEARCH_RANGE = 450  # この距離以内の敵に向かう


def lane_to_world(u: float, v: float) -> tuple[float, float]:
    """
    レーン座標 (u, v) をワールド座標 (x, z) に変換する
    """
    c, s = math.cos(LANE_ANGLE), math.sin(LANE_ANGLE)
    return u * c - v * s, u * s + v * c


def world_to_lane(x: float, z: float) -> tuple[float, float]:
    """
    ワールド座標 (x, z) をレーン座標 (u, v) に変換する
    """
    c, s = math.cos(LANE_ANGLE), math.sin(LANE_ANGLE)
    return x * c + z * s, -x * s + z * c


def get_font(size: int) -> pg.font.Font:
    """
    日本語を表示できるフォントを返す
    Windows・Mac ではインストール済みのフォントから探す．
    引数 size：文字の大きさ
    """
    path = pg.font.match_font("meiryo,yugothic,msgothic,hiraginosans,notosanscjkjp")
    if path is None:
        wsl_fonts = [
            "/mnt/c/Windows/Fonts/meiryo.ttc",
            "/mnt/c/Windows/Fonts/msgothic.ttc",
        ]
        path = next((f for f in wsl_fonts if os.path.exists(f)), None)
    return pg.font.Font(
        path, size
    )  # path が None なら既定フォント（日本語は文字化けする）


class Camera:
    """
    MOBA風に斜め上から見下ろし，チャンピオンを画面中央に捉える透視投影カメラ
    """

    PITCH = math.radians(56)  # 水平から見下ろす角度
    FOV = math.radians(40)  # 縦方向の視野角
    DIST = 1100  # 注視点からカメラまでの距離

    def __init__(self):
        self.focal = (HEIGHT / 2) / math.tan(self.FOV / 2)  # 視野角から求めた焦点距離
        self.cos, self.sin = math.cos(self.PITCH), math.sin(self.PITCH)
        self.tx, self.tz = 0.0, 0.0  # 注視点（ワールド座標）

    def follow(self, x: float, z: float, rate: float = 0.15):
        """
        注視点を (x, z) に少しずつ近づけて画面をスクロールさせる
        """
        self.tx += (x - self.tx) * rate
        self.tz += (z - self.tz) * rate

    def project(self, x: float, y: float, z: float) -> tuple[float, float, float]:
        """
        ワールド座標を画面座標に変換する
        戻り値：(画面x, 画面y, 拡大率)．拡大率は奥ほど小さい
        """
        # カメラは注視点から手前に DIST*cos，上に DIST*sin 離れた位置にある．そこからの相対位置
        dx = x - self.tx
        dy = y - self.DIST * self.sin
        dz = z - (self.tz - self.DIST * self.cos)
        depth = max(dz * self.cos - dy * self.sin, 1)  # カメラの前方向の距離
        up = dy * self.cos + dz * self.sin  # カメラの上方向の距離
        s = self.focal / depth
        return WIDTH / 2 + dx * s, HEIGHT / 2 - up * s, s


class Stage:
    """
    ステージ（道・草地・陣地・ブッシュ・タワーの土台）の地面を描画するクラス
    """

    VIEW = 1300  # 注視点からこの距離（レーン方向）までのタイルだけ描く

    def color(self, u: float, v: float) -> tuple[int, int, int]:
        """
        レーン座標 (u, v) の地面の色を返す
        """
        for u0, v0, u1, v1 in BUSHES:
            if u0 <= u < u1 and v0 <= v < v1:
                return (20, 90, 30)  # ブッシュ
        if (
            any(abs(u - tu) < TILE / 2 for tu in ALLY_TOWERS + ENEMY_TOWERS)
            and abs(v) < TILE / 2
        ):
            return (110, 110, 120)  # タワーの土台
        if u < BASE_LEN:
            return (70, 100, 170)  # 自陣
        if u > STAGE_LEN - BASE_LEN:
            return (170, 70, 70)  # 敵陣
        if abs(v) < LANE_HALF:
            return (150, 125, 90)  # 道
        return (60, 140, 60)  # 草地

    def draw(self, screen: pg.Surface, cam: Camera):
        """
        カメラの周辺の地面タイルを描画する
        """
        cam_u = world_to_lane(cam.tx, cam.tz)[0]  # 注視点のレーン上の位置
        u_start = max(0, int((cam_u - self.VIEW) // TILE) * TILE)
        u_end = min(STAGE_LEN, int(cam_u + self.VIEW))
        for v in range(-STAGE_HALF, STAGE_HALF, TILE):
            for u in range(u_start, u_end, TILE):
                corners = [
                    (u, v),
                    (u + TILE, v),
                    (u + TILE, v + TILE),
                    (u, v + TILE),
                ]  # レーン座標
                pts = []  # タイルの四隅の画面座標
                for pu, pv in corners:
                    x, z = lane_to_world(pu, pv)
                    pts.append(cam.project(x, 0, z)[:2])
                d = (
                    8 if (u + v) // TILE % 2 else 0
                )  # 市松模様でスクロールを見やすくする
                r, g, b = self.color(u + TILE / 2, v + TILE / 2)
                pg.draw.polygon(screen, (r + d, g + d, b + d), pts)


def respawn_seconds(deaths: int, elapsed: float) -> float:
    """
    復活までの待ち時間（秒）を返す．死亡回数と試合の経過時間に応じて長くなる
    引数1 deaths：今回を含む死亡回数
    引数2 elapsed：試合の経過時間（秒）
    """
    wait = RESPAWN_BASE + RESPAWN_PER_DEATH * (deaths - 1)
    return min(wait + RESPAWN_PER_MINUTE * (elapsed // 60), RESPAWN_MAX)


def enemies_in_radius(
    entities: list["Entity"], team: str, x: float, z: float, radius: float
) -> list["Entity"]:
    """
    ワールド座標 (x, z) から radius 以内にいる，team から見た敵を近い順に返す（範囲攻撃にも使う）
    """

    def distance(e: "Entity") -> float:  # 相手の体の端までの距離
        return math.hypot(e.x - x, e.z - z) - e.radius

    enemies = [e for e in entities if e.alive and e.team != team]
    return sorted([e for e in enemies if distance(e) <= radius], key=distance)


class Effect:
    """
    エンティティに一定時間かかる効果（気絶・バリア・強化・継続ダメージなど）に関するクラス
    特別な動きが必要な効果は，継承して update を上書きする
    """

    def __init__(
        self,
        seconds: float,
        stun: bool = False,
        damage_rate: float = 1.0,
        power_rate: float = 1.0,
        attack_speed_rate: float = 1.0,
        shield: float = 0,
        dps: float = 0,
        source: "Entity | None" = None,
    ):
        """
        引数1 seconds：効果時間（秒）
        引数2 stun：True なら気絶
        引数3 damage_rate：受けるダメージの倍率（0.7 なら3割減）
        引数4, 5 power_rate, attack_speed_rate：攻撃力・攻撃速度の倍率
        引数6 shield：吸収できるダメージの残り
        引数7 dps：1秒あたりの継続ダメージ
        引数8 source：効果をかけたエンティティ（継続ダメージで倒したときの報酬用）
        """
        self.frames = round(seconds * FPS)  # 残りフレーム数
        self.stun = stun
        self.damage_rate = damage_rate
        self.power_rate = power_rate
        self.attack_speed_rate = attack_speed_rate
        self.shield = shield
        self.dps = dps
        self.source = source

    def update(self, target: "Entity", game: "Game"):
        """
        効果のかかっている target に対する，1フレーム分の処理
        """
        self.frames -= 1
        if self.dps:
            target.take_damage(self.dps / FPS, self.source)


class Entity:
    """
    HPを持って戦うもの（チャンピオン・ミニオン・タワー）の共通クラス
    子クラスでは act を上書きして，1フレーム分の動き（移動など）を書く

    1フレームの流れ（Game.update_battle が全員分を順番に呼ぶ）
      1. update       ：効果と攻撃間隔を進め，act で動く
      2. auto_attack  ：射程内の敵を通常攻撃する
      3. apply_damage ：受けたダメージをまとめてHPに反映する
    全員が攻撃し終えてからHPを減らすので，処理の順番で有利・不利が出ない
    """

    def __init__(
        self,
        u: float,
        v: float,
        team: str,
        img: pg.Surface,
        *,
        max_hp: float,
        power: float,
        attack_range: float,
        attack_interval: float,
        speed: float = 0,
        size: float = 90,
        radius: float = 30,
        projectile_speed: float = 0,
    ):
        """
        引数1, 2 u, v：初期位置（足元）のレーン座標
        引数3 team：陣営（"ally" または "enemy"）
        引数4 img：画像
        max_hp, power：最大HP，攻撃力
        attack_range：通常攻撃の射程（相手の体の端まで届けば当たる）
        attack_interval：通常攻撃の間隔（秒）
        speed：1フレームあたりの移動距離
        size, radius：ワールド座標での画像の高さ，体の半径
        projectile_speed：通常攻撃の弾の速さ．0 なら弾を撃たず直接当てる
        """
        self.x, self.z = lane_to_world(u, v)  # 足元のワールド座標
        self.team = team
        self.img = img
        self.max_hp = self.hp = max_hp
        self.power = power
        self.attack_range = attack_range
        self.attack_interval = attack_interval
        self.speed = speed
        self.size = size
        self.radius = radius
        self.projectile_speed = projectile_speed
        self.cooldown = 0.0  # 次の通常攻撃までの残りフレーム数
        self.frames_since_attack = math.inf  # 最後に攻撃してからのフレーム数
        self.effects: list[Effect] = []
        self.damages: list[tuple[float, Entity | None]] = []  # HPに反映前の (ダメージ, 攻撃者)
        self.dire = self.forward()  # 向いている方向 (x, z) の単位ベクトル

    @property
    def alive(self) -> bool:
        return self.hp > 0

    @property
    def can_act(self) -> bool:
        """
        行動できるか（生きていて，気絶していない）
        """
        return self.alive and not any(e.stun for e in self.effects)

    @property
    def removable(self) -> bool:
        """
        True になると Game.entities から取り除かれる
        """
        return not self.alive

    def forward(self) -> tuple[float, float]:
        """
        相手の陣地へ向かう方向 (x, z) の単位ベクトルを返す
        """
        return lane_to_world(1 if self.team == "ally" else -1, 0)

    def current_power(self) -> float:
        """
        効果を反映した攻撃力を返す
        """
        return self.power * math.prod(e.power_rate for e in self.effects)

    def take_damage(self, amount: float, attacker: "Entity | None" = None):
        """
        ダメージを受ける．HPを減らす処理は必ずここを通す（HPが減るのはフレームの最後）
        引数1 amount：ダメージ量
        引数2 attacker：攻撃したエンティティ
        """
        if not self.alive:
            return
        for effect in self.effects:  # 被ダメージ減
            amount *= effect.damage_rate
        for effect in self.effects:  # バリア
            absorbed = min(effect.shield, amount)
            effect.shield -= absorbed
            amount -= absorbed
        self.damages.append((amount, attacker))

    def apply_damage(self, game: "Game"):
        """
        このフレームに受けたダメージをHPに反映し，HPが0になったら倒れる
        """
        damages, self.damages = self.damages, []
        for amount, attacker in damages:
            self.hp = max(self.hp - amount, 0)
            if not self.alive:
                self.on_death(game)
                if attacker is not None:
                    attacker.on_kill(self)
                return

    def heal(self, amount: float):
        """
        HPを回復する（最大HPは超えない．倒れているときは回復しない）
        """
        if self.alive:
            self.hp = min(self.hp + amount, self.max_hp)

    def on_death(self, game: "Game"):
        """
        倒れたときに呼ばれる．特別な処理がある子クラスで上書きする
        """

    def on_kill(self, victim: "Entity"):
        """
        敵 victim を倒したときに呼ばれる．報酬を得る子クラスで上書きする
        """

    def can_be_seen_by(self, viewer: "Entity") -> bool:
        """
        敵 viewer から見えるか．False なら通常攻撃で狙われず，プレイヤーの画面にも映らない
        茂みに隠れる子クラスで上書きする（viewer の位置と frames_since_attack が使える）
        """
        return True

    def can_target(self, other: "Entity") -> bool:
        """
        敵 other を通常攻撃で狙えるか
        """
        return other.can_be_seen_by(self)

    def find_target(self, entities: list["Entity"]) -> "Entity | None":
        """
        射程内で狙える一番近い敵を返す．いなければ None
        """
        for enemy in enemies_in_radius(
            entities, self.team, self.x, self.z, self.attack_range
        ):
            if self.can_target(enemy):
                return enemy
        return None

    def auto_attack(self, game: "Game"):
        """
        攻撃間隔が空いていて，射程内に狙える敵がいれば通常攻撃する
        """
        if not self.can_act or self.cooldown > 0:
            return
        target = self.find_target(game.entities)
        if target is not None:
            self.attack(target, game)

    def attack(self, target: "Entity", game: "Game"):
        """
        target に通常攻撃を1回する
        """
        speed_rate = math.prod(e.attack_speed_rate for e in self.effects)
        self.cooldown = self.attack_interval * FPS / speed_rate
        self.frames_since_attack = 0
        damage = self.current_power()
        if self.projectile_speed:
            game.projectiles.append(
                Projectile(self, damage, self.projectile_speed, target=target)
            )
        else:
            target.take_damage(damage, self)

    def move(self, dx: float, dz: float):
        """
        ワールド座標の (dx, dz) 方向を向き，speed だけ移動する
        """
        norm = math.hypot(dx, dz)  # 斜め移動が速くならないように正規化
        if norm == 0:
            return
        self.dire = (dx / norm, dz / norm)
        self.place(
            self.x + self.speed * self.dire[0], self.z + self.speed * self.dire[1]
        )

    def place(self, x: float, z: float):
        """
        ワールド座標 (x, z) に置く．ステージの外なら端に収める
        向きは変えないので，瞬間移動・飛び退き・引き寄せなどにも使える
        """
        u, v = world_to_lane(x, z)
        u = min(max(u, 0), STAGE_LEN)
        v = min(
            max(v, -STAGE_HALF + 20), STAGE_HALF - 20
        )  # 体がはみ出さないよう端から20空ける
        self.x, self.z = lane_to_world(u, v)

    def update(self, game: "Game"):
        """
        効果と攻撃間隔を1フレーム分進め，行動できるなら act を呼ぶ
        """
        if not self.alive:
            return
        self.effects = [e for e in self.effects if e.frames > 0]
        for effect in self.effects[:]:
            effect.update(self, game)
        self.cooldown = max(self.cooldown - 1, 0)
        self.frames_since_attack += 1
        if self.can_act:
            self.act(game)

    def act(self, game: "Game"):
        """
        1フレーム分の動き．標準では何もしない（通常攻撃は auto_attack が行う）
        """

    def draw(self, screen: pg.Surface, cam: Camera):
        """
        奥行きに応じて拡大縮小し，足元の影・HPバーと一緒に描画する
        """
        sx, sy, s = cam.project(self.x, 0, self.z)  # 足元の画面座標と拡大率
        h = self.size * s
        w = h * self.img.get_width() / self.img.get_height()
        shadow = pg.Rect(0, 0, w * 0.8, w * 0.25)  # 画像の幅より少し小さい横長の楕円
        shadow.center = int(sx), int(sy)
        pg.draw.ellipse(screen, (30, 50, 30), shadow)
        self.draw_ground(screen, cam)
        img = pg.transform.scale(self.img, (int(w), int(h)))
        rect = img.get_rect(midbottom=(sx, sy))
        screen.blit(img, rect)
        self.draw_hp_bar(screen, rect, s)

    def draw_hp_bar(self, screen: pg.Surface, img_rect: pg.Rect, scale: float):
        """
        画像の上にHPバーを描画する（未実装．画面表示の担当がここに書く）
        引数2, 3 img_rect, scale：画面上の画像の範囲，拡大率
        """

    def draw_ground(self, screen: pg.Surface, cam: Camera):
        """
        影と画像の間に，足元の地面へ描くものがある子クラスで上書きする
        """


class Projectile:
    """
    矢・火球・タワーの弾など，飛んで敵に当たるものに関するクラス
    """

    def __init__(
        self,
        owner: Entity,
        damage: float,
        speed: float,
        target: Entity | None = None,
        max_dist: float = 800,
        radius: float = 12,
    ):
        """
        引数1 owner：撃ったエンティティ．その足元から，向いている方向へ飛ぶ
        引数2, 3 damage, speed：ダメージ，1フレームあたりの移動距離
        引数4 target：指定するとその敵を追尾する．None なら直進し，最初に触れた敵に当たる
        引数5 max_dist：直進する弾が消えるまでの距離
        引数6 radius：弾の半径
        """
        # shortcut: 1フレームに1回だけ当たりを調べるので，speed が敵の直径（約60）を超えるとすり抜ける．超える弾を作るなら移動を分割する
        self.owner = owner
        self.x, self.z = owner.x, owner.z
        self.dire = owner.dire
        self.damage = damage
        self.speed = speed
        self.target = target
        self.dist_left = max_dist
        self.radius = radius
        self.alive = True

    def update(self, game: "Game"):
        """
        弾を1フレーム分進める．当たったら on_hit を呼んで消える
        """
        if self.target is None:
            self.fly_straight(game)
        else:
            self.chase(self.target, game)

    def fly_straight(self, game: "Game"):
        """
        まっすぐ進み，最初に触れた敵に当たる
        """
        self.step()
        self.dist_left -= self.speed
        hits = enemies_in_radius(
            game.entities, self.owner.team, self.x, self.z, self.radius
        )
        if hits:
            self.on_hit(hits[0], game)
        if hits or self.dist_left <= 0:
            self.alive = False

    def chase(self, target: Entity, game: "Game"):
        """
        target を追いかける．先に target が倒れたら消える
        """
        if not target.alive:
            self.alive = False
            return
        dx, dz = target.x - self.x, target.z - self.z
        dist = math.hypot(dx, dz)
        if dist <= self.speed + self.radius + target.radius:  # このフレームで届く
            self.on_hit(target, game)
            self.alive = False
            return
        self.dire = (dx / dist, dz / dist)
        self.step()

    def step(self):
        """
        dire の方向へ speed だけ進む
        """
        self.x += self.speed * self.dire[0]
        self.z += self.speed * self.dire[1]

    def on_hit(self, enemy: Entity, game: "Game"):
        """
        敵 enemy に当たったときの処理．爆発などをさせる弾で上書きする
        """
        enemy.take_damage(self.damage, self.owner)

    def draw(self, screen: pg.Surface, cam: Camera):
        """
        弾を円で描画する
        """
        sx, sy, s = cam.project(self.x, 40, self.z)  # 体の中央あたりの高さを飛ぶ
        pg.draw.circle(
            screen, TEAM_COLORS[self.owner.team], (sx, sy), max(self.radius * s, 1)
        )


class Skill:
    """
    スキルとサモナースペルの共通クラス．効果は，継承して cast に書く
    """

    def __init__(self, name: str, cooldown: float, level: int = 0, max_level: int = 5):
        """
        引数1 name：表示する名前
        引数2 cooldown：クールダウン（秒）
        引数3, 4 level, max_level：現在のレベル（0 は未習得），最大レベル
        """
        self.name = name
        self.cooldown = cooldown
        self.level = level
        self.max_level = max_level
        self.remain = 0  # 次に使えるまでの残りフレーム数

    def update(self):
        """
        クールダウンを1フレーム分進める
        """
        self.remain = max(self.remain - 1, 0)

    def use(self, user: "Champion", game: "Game") -> bool:
        """
        使える状態なら発動する．戻り値：発動したら True
        """
        if self.level == 0 or self.remain > 0 or not user.can_act:
            return False
        self.remain = round(self.cooldown * FPS)
        self.cast(user, game)
        return True

    def cast(self, user: "Champion", game: "Game"):
        """
        スキルの効果．子クラスで必ず上書きする
        """
        raise NotImplementedError


class Champion(Entity):
    """
    チャンピオンの共通クラス（スキル・復活）．誰が動かすかは子クラスの act で決める
    """

    def __init__(self, u: float, v: float, team: str):
        """
        引数1, 2 u, v：初期位置と復活位置（足元）のレーン座標
        引数3 team：陣営（"ally" または "enemy"）
        """
        self.img_l = pg.image.load("fig/3.png")  # 元画像は左向き
        self.img_r = pg.transform.flip(self.img_l, True, False)
        # 能力値は仮．4体のチャンピオンを作るときに置き換える
        super().__init__(
            u,
            v,
            team,
            self.img_r if team == "ally" else self.img_l,
            max_hp=600,
            power=50,
            attack_range=120,
            attack_interval=1.0,
            speed=5,
        )
        self.spawn_pos = (u, v)
        self.skills: list[Skill] = []
        self.deaths = 0  # 死亡回数
        self.respawn = 0  # 復活までの残りフレーム数

    @property
    def removable(self) -> bool:
        return False  # 死んでも復活するので取り除かない

    def update(self, game: "Game"):
        """
        スキルのクールダウンを進める．倒れている間は復活を待つ
        """
        for skill in self.skills:
            skill.update()
        if self.alive:
            super().update(game)
        else:
            self.respawn -= 1
            if self.respawn <= 0:
                self.revive()

    def on_death(self, game: "Game"):
        """
        死亡回数を増やし，復活までの待ち時間を決める
        """
        self.deaths += 1
        self.respawn = round(respawn_seconds(self.deaths, game.frame / FPS) * FPS)

    def revive(self):
        """
        自分の陣地に，HP全回復で復活する
        """
        self.hp = self.max_hp
        self.effects.clear()
        self.cooldown = 0
        self.frames_since_attack = math.inf
        self.x, self.z = lane_to_world(*self.spawn_pos)
        self.dire = self.forward()
        self.img = self.img_r if self.dire[0] > 0 else self.img_l

    def move(self, dx: float, dz: float):
        """
        移動し，左右の向きに合わせて画像を切り替える
        """
        super().move(dx, dz)
        if dx:
            self.img = self.img_r if dx > 0 else self.img_l

    def draw_ground(self, screen: pg.Surface, cam: Camera):
        self.draw_ring(screen, cam)

    def draw_ring(self, screen: pg.Surface, cam: Camera, r: float = 55):
        """
        足元の地面に，向いている方向を指す矢印付きのリングを描画する
        引数3 r：リングの半径（ワールド座標）
        """
        color = TEAM_COLORS[self.team]

        def ground(
            dx: float, dz: float
        ) -> tuple[float, float]:  # 足元からの相対位置を画面座標に
            return cam.project(self.x + dx, 0, self.z + dz)[:2]

        ring = [
            ground(r * math.cos(t), r * math.sin(t))
            for t in (i * 2 * math.pi / 32 for i in range(32))
        ]
        pg.draw.polygon(screen, color, ring, 3)
        fx, fz = self.dire  # 前方向
        px, pz = -fz, fx  # 前方向に垂直な方向
        tip, base, half_w = r + 30, r - 5, 18  # 先端・根元の中心からの距離，根元の半幅
        arrow = [
            ground(fx * tip, fz * tip),
            ground(fx * base + px * half_w, fz * base + pz * half_w),
            ground(fx * base - px * half_w, fz * base - pz * half_w),
        ]
        pg.draw.polygon(screen, color, arrow)


class PlayerChampion(Champion):
    """
    プレイヤーがWASDで操作するチャンピオンに関するクラス
    """

    delta = {  # 押下キーと移動方向 (x, z) の辞書．画面の上下左右に動く
        pg.K_w: (0, +1),
        pg.K_s: (0, -1),
        pg.K_a: (-1, 0),
        pg.K_d: (+1, 0),
    }

    def act(self, game: "Game"):
        """
        押下キーに応じて移動する
        """
        key_lst = pg.key.get_pressed()
        dx = sum(d[0] for k, d in self.delta.items() if key_lst[k])
        dz = sum(d[1] for k, d in self.delta.items() if key_lst[k])
        self.move(dx, dz)

    def can_target(self, other: Entity) -> bool:
        """
        向いている方向の敵だけを狙う
        """
        dx, dz = other.x - self.x, other.z - self.z
        # 内積＝距離×cos(角度) なので，cos を比べれば角度の範囲内かが分かる
        dot = dx * self.dire[0] + dz * self.dire[1]
        limit = math.hypot(dx, dz) * math.cos(math.radians(PLAYER_ATTACK_ANGLE))
        return dot >= limit and super().can_target(other)


class Tower(Entity):
    """
    タワーに関するクラス（型のみ．タワーの担当が中身を書く）
    """

    def __init__(self, u: float, team: str):
        """
        引数1 u：レーン座標の u（v は 0）
        引数2 team：陣営（"ally" または "enemy"）
        """
        img = pg.Surface((40, 100))  # 仮の画像
        img.fill(TEAM_COLORS[team])
        # 能力値は仮．弾で攻撃させるなら projectile_speed も渡す
        super().__init__(
            u, 0, team, img, max_hp=100, power=10, attack_range=100, attack_interval=1.0
        )


class Minion(Entity):
    """
    ミニオンに関するクラス（型のみ．ミニオンの担当が中身を書く）
    """

    def __init__(self, u: float, v: float, team: str):
        """
        引数1, 2 u, v：初期位置（足元）のレーン座標
        引数3 team：陣営（"ally" または "enemy"）
        """
        img = pg.Surface((40, 50))  # 仮の画像
        img.fill(TEAM_COLORS[team])
        # 能力値は仮．進軍させるなら speed も渡す
        super().__init__(
            u, v, team, img, max_hp=100, power=10, attack_range=100, attack_interval=1.0
        )

    def act(self, game: "Game"):
        """
        1フレーム分の動き（未実装．進軍の処理をここに書く）
        """


class Game:
    """
    ゲーム全体の流れ（選択画面 → 戦闘 → 勝敗画面）を管理するクラス
    """

    def __init__(self):
        pg.display.set_caption("League The K0katon")
        self.screen = pg.display.set_mode((WIDTH, HEIGHT))
        self.clock = pg.time.Clock()
        self.font = get_font(40)
        self.cam = Camera()
        self.stage = Stage()
        self.reset()
        self.scene = (
            "select"  # 画面の状態："select"（選択）→"battle"（戦闘）→"result"（勝敗）
        )
        self.result = ""

    def reset(self):
        """
        戦闘の状態を最初に戻す
        """
        self.player = PlayerChampion(200, 0, "ally")
        self.entities: list[Entity] = [self.player]  # 戦闘に参加する全エンティティ
        self.projectiles: list[Projectile] = []  # 飛んでいる弾
        self.frame = 0  # 戦闘開始からのフレーム数

    def start_battle(self):
        """
        チャンピオンを自陣に置いて戦闘を始める
        """
        self.reset()
        self.cam.tx, self.cam.tz = self.player.x, self.player.z
        self.scene = "battle"

    def handle_event(self, event: pg.event.Event):
        """
        画面ごとのクリック・キー入力を処理する
        """
        left_click = event.type == pg.MOUSEBUTTONDOWN and event.button == 1
        if left_click and self.scene == "select":
            self.start_battle()
        elif left_click and self.scene == "result":
            self.scene = "select"
        # shortcut: 勝敗判定（タワー機能）ができるまで Enter で仮に勝敗画面へ移る．実装後に置き換える
        elif (
            event.type == pg.KEYDOWN
            and event.key == pg.K_RETURN
            and self.scene == "battle"
        ):
            self.result = "WIN"
            self.scene = "result"

    def update_battle(self):
        """
        戦闘を1フレーム分進める（順番の理由は Entity の説明を参照）
        """
        self.frame += 1
        for obj in self.entities + self.projectiles:
            obj.update(self)
        for entity in self.entities:
            entity.auto_attack(self)
        for entity in self.entities:
            entity.apply_damage(self)
        self.entities = [e for e in self.entities if not e.removable]
        self.projectiles = [p for p in self.projectiles if p.alive]
        self.cam.follow(self.player.x, self.player.z)

    def draw_battle(self):
        """
        ステージと，プレイヤーから見えるエンティティ・弾を奥から順に描画する
        """
        self.screen.fill((15, 20, 30))
        self.stage.draw(self.screen, self.cam)
        visible = [
            e
            for e in self.entities
            if e.alive
            and (e.team == self.player.team or e.can_be_seen_by(self.player))
        ]
        for obj in sorted(visible + self.projectiles, key=lambda o: -o.z):
            obj.draw(self.screen, self.cam)
        if not self.player.alive:
            self.draw_text(f"復活まで {math.ceil(self.player.respawn / FPS)} 秒")

    def draw_text(self, text: str):
        """
        画面中央に文字を表示する
        """
        txt = self.font.render(text, True, (255, 255, 255))
        self.screen.blit(txt, txt.get_rect(center=(WIDTH / 2, HEIGHT / 2)))

    def run(self):
        """
        メインループ
        """
        while True:
            for event in pg.event.get():
                if event.type == pg.QUIT:
                    return
                self.handle_event(event)

            if self.scene == "select":
                self.screen.fill((20, 20, 40))
                self.draw_text("クリックでスタート")
            elif self.scene == "battle":
                self.update_battle()
                self.draw_battle()
            elif self.scene == "result":
                self.screen.fill((0, 0, 0))
                self.draw_text(f"{self.result}  (クリックで選択画面へ)")
            pg.display.update()
            self.clock.tick(FPS)


if __name__ == "__main__":
    pg.init()
    Game().run()
    pg.quit()
    sys.exit()
