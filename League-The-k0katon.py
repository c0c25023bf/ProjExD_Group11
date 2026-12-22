import math
import os
import sys
import pygame as pg

WIDTH = 1200  # ゲームウィンドウの幅
HEIGHT = 900  # ゲームウィンドウの高さ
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


class Champion:
    """
    プレイヤーが操作するチャンピオンに関するクラス
    """

    delta = {  # 押下キーと移動方向 (x, z) の辞書．画面の上下左右に動く
        pg.K_w: (0, +1),
        pg.K_s: (0, -1),
        pg.K_a: (-1, 0),
        pg.K_d: (+1, 0),
    }

    def __init__(self, u: float, v: float):
        """
        引数1, 2 u, v：初期位置（足元）のレーン座標
        """
        self.img_l = pg.image.load("fig/3.png")  # 元画像は左向き
        self.img_r = pg.transform.flip(self.img_l, True, False)
        self.img = self.img_r
        self.x, self.z = lane_to_world(u, v)  # 足元のワールド座標
        self.size = 90  # ワールド座標での画像の高さ
        self.speed = 5  # 1フレームあたりの移動距離
        self.dire = lane_to_world(
            1, 0
        )  # 向いている方向 (x, z) の単位ベクトル．最初は敵陣の方向

    def update(self, key_lst):
        """
        押下キーに応じてチャンピオンを移動させる（ステージの外には出ない）
        """
        vx = sum(d[0] for k, d in self.delta.items() if key_lst[k])
        vz = sum(d[1] for k, d in self.delta.items() if key_lst[k])
        if vx == 0 and vz == 0:
            return
        norm = math.hypot(vx, vz)  # 斜め移動が速くならないように正規化
        self.dire = (vx / norm, vz / norm)
        u, v = world_to_lane(
            self.x + self.speed * self.dire[0], self.z + self.speed * self.dire[1]
        )
        u = min(max(u, 0), STAGE_LEN)
        v = min(
            max(v, -STAGE_HALF + 20), STAGE_HALF - 20
        )  # 体がはみ出さないよう端から20空ける
        self.x, self.z = lane_to_world(u, v)
        if vx:
            self.img = self.img_r if vx > 0 else self.img_l

    def draw(self, screen: pg.Surface, cam: Camera):
        """
        奥行きに応じて拡大縮小し，足元の影と一緒に描画する
        """
        sx, sy, s = cam.project(self.x, 0, self.z)  # 足元の画面座標と拡大率
        h = self.size * s
        w = h * self.img.get_width() / self.img.get_height()
        shadow = pg.Rect(0, 0, w * 0.8, w * 0.25)  # 画像の幅より少し小さい横長の楕円
        shadow.center = int(sx), int(sy)
        pg.draw.ellipse(screen, (30, 50, 30), shadow)
        self.draw_ring(screen, cam)
        img = pg.transform.scale(self.img, (int(w), int(h)))
        screen.blit(img, img.get_rect(midbottom=(sx, sy)))

    def draw_ring(self, screen: pg.Surface, cam: Camera, r: float = 55):
        """
        足元の地面に，向いている方向を指す矢印付きのリングを描画する
        引数3 r：リングの半径（ワールド座標）
        """
        color = (80, 200, 255)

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
        self.player = Champion(200, 0)
        self.scene = (
            "select"  # 画面の状態："select"（選択）→"battle"（戦闘）→"result"（勝敗）
        )
        self.result = ""

    def start_battle(self):
        """
        チャンピオンを自陣に置いて戦闘を始める
        """
        self.player = Champion(200, 0)
        self.cam.tx, self.cam.tz = self.player.x, self.player.z
        self.scene = "battle"

    def handle_event(self, event: pg.event.Event):
        """
        画面ごとのクリック・キー入力を処理する
        """
        if event.type == pg.MOUSEBUTTONDOWN and self.scene == "select":
            self.start_battle()
        elif event.type == pg.MOUSEBUTTONDOWN and self.scene == "result":
            self.scene = "select"
        # shortcut: 勝敗判定（タワー機能）ができるまで Enter で仮に勝敗画面へ移る．実装後に置き換える
        elif (
            event.type == pg.KEYDOWN
            and event.key == pg.K_RETURN
            and self.scene == "battle"
        ):
            self.result = "WIN"
            self.scene = "result"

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
                self.player.update(pg.key.get_pressed())
                self.cam.follow(self.player.x, self.player.z)
                self.screen.fill((15, 20, 30))
                self.stage.draw(self.screen, self.cam)
                self.player.draw(self.screen, self.cam)
            elif self.scene == "result":
                self.screen.fill((0, 0, 0))
                self.draw_text(f"{self.result}  (クリックで選択画面へ)")
            pg.display.update()
            self.clock.tick(50)


if __name__ == "__main__":
    pg.init()
    Game().run()
    pg.quit()
    sys.exit()
