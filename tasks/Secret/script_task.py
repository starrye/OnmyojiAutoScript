import difflib
import random
import time
from cached_property import cached_property
from datetime import datetime

from module.exception import TaskEnd
from module.logger import logger
from module.base.timer import Timer
from module.atom.ocr import RuleOcr
from module.atom.click import RuleClick

from tasks.GameUi.game_ui import GameUi
from tasks.GameUi.page import page_main, page_secret_zones, page_shikigami_records
from tasks.Secret.config import SecretConfig, Secret
from tasks.Secret.assets import SecretAssets
from tasks.Secret.zone_list import ZONE_NAMES, ZONE_ORDINALS, ZONE_LABELS
from tasks.Component.GeneralBattle.general_battle import GeneralBattle
from tasks.Component.GeneralBattle.config_general_battle import GeneralBattleConfig
from tasks.Component.SwitchSoul.switch_soul import SwitchSoul
from tasks.Component.GeneralBuff.config_buff import BuffClass
from tasks.WeeklyTrifles.assets import WeeklyTriflesAssets
from tasks.ActivityShikigami.assets import ActivityShikigamiAssets


# 战斗结算页 / 失败页底部都有「点击屏幕继续」，点掉才会回到秘闻副本详情页。
# 注意必须用 exact 匹配，否则准备页的「点击式神区域进行配置」会被误认。
O_CONTINUE = RuleOcr(roi=(420, 640, 440, 80), area=(420, 640, 440, 80), mode="Full",
                     method="Default", keyword="点击屏幕继续", name="secret_continue")
# 「点击屏幕继续」的点击区域（屏幕底部中央）
C_CONTINUE = RuleClick(roi_front=(560, 650, 170, 55), roi_back=(560, 650, 170, 55),
                       name="secret_continue")
# 新副本进场剧情右上角「跳过」（优先点；找不到再隔几秒点一次屏幕）
O_STORY_SKIP = RuleOcr(roi=(1040, 8, 220, 70), area=(1040, 8, 220, 70), mode="Single",
                       method="Default", keyword="跳过", name="secret_story_skip")
O_CONFIRM_SKIP = RuleOcr(roi=(560, 380, 280, 120), area=(560, 380, 280, 120), mode="Single",
                         method="Default", keyword="确认跳过", name="secret_confirm_skip")
C_STORY_TAP = RuleClick(roi_front=(600, 620, 80, 50), roi_back=(600, 620, 80, 50),
                        name="secret_story_tap")


class ScriptTask(GameUi, GeneralBattle, SwitchSoul, SecretAssets):
    lay_list = ['壹', '贰', '叁', '肆', '伍', '陆', '柒', '捌', '玖', '拾']

    @cached_property
    def match_layer(self) -> dict:
        return {
            '壹': 1, '贰': 2,
            '叁': 3, '肆': 4,
            '伍': 5, '陆': 6,
            '柒': 7, '捌': 8,
            '玖': 9, '拾': 10,
        }

    @cached_property
    def battle_config(self) -> GeneralBattleConfig:
        conf = self.config.model.secret.general_battle
        conf.lock_team_enable = False
        return conf

    def run(self):
        self.check_time()
        secret: Secret = self.config.secret
        con = secret.secret_config
        if secret.switch_soul.enable:
            self.goto_page(page_shikigami_records)
            self.run_switch_soul(secret.switch_soul.switch_group_team)
        if secret.switch_soul.enable_switch_by_name:
            self.goto_page(page_shikigami_records)
            self.run_switch_soul_by_name(secret.switch_soul.group_name, secret.switch_soul.team_name)
        self.goto_page(page_secret_zones)

        # 新版客户端：秘闻副本列表可上下滚动，共 38 个类型（见 zone_list.ZONE_NAMES）。
        # 流程：选定起始类型与起始层后，在该副本内连打后续层，直到第一次打不过，再切下一个副本。
        start_index, start_name = self.resolve_start_zone(con.start_zone)
        logger.info(f'Start from zone #{start_index + 1} {start_name}, layer {con.start_layer}')
        processed = []
        index = 0
        first = True
        reached_start = False
        self.scroll_to_top()
        # 滚顶后多停一会，等列表回弹/对齐再 OCR，避免第几个错位
        self.pause(1.2, 1.8)
        while 1:
            self.pause(0.8, 1.2)
            self.screenshot()
            items = self.ocr_card_items()
            progressed = False
            for ax, ay in self.ZONE_CARDS:
                title = self.card_title_at(items, ax, ay)
                if not title:
                    continue
                if any(self.similar_title(title, t) for t in processed):
                    continue
                # 新出现的类型，按扫描顺序计数
                processed.append(title)
                index += 1
                if not reached_start:
                    # 以副本名为准（避免滑动漏卡导致「第几个」错位）
                    if self.similar_title(title, start_name):
                        reached_start = True
                    else:
                        logger.info(f'Skip secret zone #{index}: {title}')
                        continue
                logger.hr(f'Secret zone #{index}: {title}', 2)
                self.device.click(x=ax, y=ay, control_name='SECRET_ZONE_CARD')
                self.pause(1.2, 2.2)
                if not self.enter_zone():
                    self.back_to_zone_list()
                    self.pause(*self.ZONE_GAP)
                    progressed = True
                    break
                self.pause(1.0, 2.0)
                # 起始副本用配置层数；后续副本从游戏当前可选层接着打，打到第一次失败再换
                self.challenge_zone_until_fail(start_layer=con.start_layer if first else None)
                first = False
                self.back_to_zone_list()
                # 类型之间停顿一下，避免切换过快
                self.pause(*self.ZONE_GAP)
                progressed = True
                break
            if progressed:
                # 列表停留在原位置，重新识别当前屏继续
                continue
            # 当前屏没有新类型了，往下滚一行继续
            if not self.scroll_zone_list(down=True):
                break
        logger.info(f'Secret zones processed: {len(processed)}')

        self.ui_click(self.I_UI_BACK_YELLOW, self.I_CHECK_MAIN, interval=1.5)
        self.goto_page(page_main)
        self.set_next_run(task='Secret', success=True, finish=True)
        raise TaskEnd('Secret')

    # 秘闻副本列表页的八张类型卡片点击位置（2 列 × 4 行，1280×720）
    ZONE_CARDS = (
        (330, 209), (690, 209),
        (330, 337), (690, 337),
        (330, 464), (690, 464),
        (330, 592), (690, 592),
    )
    # 「第几个」/「第几个·名称」/纯名称 → 序号（0 起）
    ZONE_INDEX = {
        **{ordi: i for i, ordi in enumerate(ZONE_ORDINALS)},
        **{label: i for i, label in enumerate(ZONE_LABELS)},
        **{name: i for i, name in enumerate(ZONE_NAMES)},
    }
    # 卡片标题所在行相对卡片中心的偏移与容差
    TITLE_Y_OFFSET = (-80, -5)
    # 列表最多滚多少步（38 个类型约 5 屏，留点余量）
    MAX_SCROLL_STEPS = 60
    # 配置里的层数文字（最新层由游戏自己选中，不需要点）
    START_LAYERS = ('壹', '贰', '叁', '肆', '伍', '陆', '柒', '捌', '玖', '拾')
    # 两个类型之间的停顿（秒），避免切换太快
    ZONE_GAP = (3.5, 6.0)
    # 单个副本内最多连打多少场（拾层封顶）
    MAX_LAYER_BATTLES = 10
    # 找「跳过」的最短间隔（秒），避免 OCR 狂刷
    STORY_SKIP_INTERVAL = 1.5
    # 找不到跳过时，隔 1~2 秒随机点一次屏幕推进对话
    STORY_TAP_INTERVAL = (1.0, 2.0)

    @staticmethod
    def pause(low: float, high: float) -> None:
        """随机停顿，避免点击节奏过于机械/过快。"""
        time.sleep(random.uniform(low, high))

    def handle_popup(self) -> bool:
        """
        处理切类型/进场时弹出的确认框、提示框、战斗失败页等。
        :return: 是否点了东西
        """
        if self.appear_then_click(self.I_UI_CONFIRM, interval=1.2):
            return True
        if self.appear_then_click(self.I_UI_CONFIRM_OLD, interval=1.2):
            return True
        if self.appear_then_click(self.I_UI_GOTIT_SMALL, interval=1.2):
            return True
        if self.appear_then_click(self.I_FALSE, interval=1.2):
            return True
        return False

    def _story_timer(self, name: str, interval: float) -> Timer:
        """剧情推进用的节流计时器；首次立刻可执行，之后按 interval 节流。"""
        key = f'_secret_story_{name}'
        timer = getattr(self, key, None)
        if timer is None or abs(timer.limit - interval) > 1e-6:
            timer = Timer(interval).start()
            timer._current = time.time() - interval
            setattr(self, key, timer)
        return timer

    def _next_story_tap_interval(self) -> float:
        low, high = self.STORY_TAP_INTERVAL
        return random.uniform(low, high)

    def skip_dialog(self, allow_blind_tap: bool = True) -> bool:
        """
        推进新副本进场/层间剧情：
        1. 优先点右上角「跳过」及「确认跳过」
        2. 找不到跳过时，隔几秒点一次屏幕，把对话点完即可
        :param allow_blind_tap: 已在详情页时不要盲点（会误点「剧情」）
        :return: 是否做了点击
        """
        if self.appear_then_click(ActivityShikigamiAssets.I_CONFIRM_SKIP, interval=1.0):
            logger.info('Confirm skip story dialog')
            return True
        if self.appear_then_click(self.I_UI_CONFIRM, interval=1.0):
            return True
        if self.appear_then_click(self.I_UI_CONFIRM_OLD, interval=1.0):
            return True

        skip_timer = self._story_timer('skip', self.STORY_SKIP_INTERVAL)
        if skip_timer.reached():
            skip_timer.reset()
            if self.appear(ActivityShikigamiAssets.I_SKIP_BUTTON):
                self.appear_then_click(ActivityShikigamiAssets.I_SKIP_BUTTON)
                logger.info('Skip story dialog (template)')
                return True
            text = O_STORY_SKIP.ocr(self.device.image)
            if isinstance(text, str) and text and '跳过' in text.replace(' ', ''):
                x, y = O_STORY_SKIP.coord()
                logger.info(f'Skip story dialog (OCR: {text})')
                self.device.click(x=x, y=y, control_name=O_STORY_SKIP.name)
                return True
            confirm = O_CONFIRM_SKIP.ocr(self.device.image)
            if isinstance(confirm, str) and confirm and '确认跳过' in confirm.replace(' ', ''):
                x, y = O_CONFIRM_SKIP.coord()
                logger.info(f'Confirm skip story dialog (OCR: {confirm})')
                self.device.click(x=x, y=y, control_name=O_CONFIRM_SKIP.name)
                return True

        if not allow_blind_tap:
            return False
        # 已在详情页仍盲点会连点「剧情」区域，直接放弃
        if self.appear(self.I_SE_FIRE):
            return False

        if getattr(self, '_secret_story_tap', None) is None:
            first = self._next_story_tap_interval()
            self._secret_story_tap = Timer(first).start()
            self._secret_story_tap._current = time.time() - first
        tap_timer = self._secret_story_tap
        if tap_timer.reached():
            next_interval = self._next_story_tap_interval()
            self._secret_story_tap = Timer(next_interval).start()
            x, y = C_STORY_TAP.coord()
            # 轮换 control_name，避免 GameTooManyClickError
            n = getattr(self, '_secret_story_tap_i', 0) + 1
            self._secret_story_tap_i = n
            if n % 5 == 0:
                self.device.click_record_clear()
            name = f'secret_story_tap_{n % 8}'
            logger.info(f'No skip button, tap screen ({x}, {y}), next in {next_interval:.1f}s')
            self.device.click(x=x, y=y, control_name=name)
            return True
        return False

    def enter_zone(self, timeout: float = 90) -> bool:
        """
        在秘闻副本列表页点「进入」，直到详情页出现「挑战」按钮。
        期间可能播放剧情/弹出提示：优先点「跳过」，找不到再隔几秒点屏幕。
        :return: 是否成功进入
        """
        timer = Timer(timeout).start()
        while 1:
            self.screenshot()
            if self.appear(self.I_SE_FIRE):
                return True
            if timer.reached():
                logger.warning('Failed to enter this secret zone')
                return False
            if self.appear_then_click(self.I_SE_ENTER, interval=1.5):
                continue
            if self.skip_dialog(allow_blind_tap=True):
                continue
            if self.handle_popup():
                continue
            self.pause(0.4, 0.8)

    def is_on_continue_page(self) -> bool:
        """是否停在结算页 / 失败页（底部有「点击屏幕继续」）。"""
        return O_CONTINUE.ocr(self.device.image, exact=True) != (0, 0, 0, 0)

    def dismiss_continue_page(self, max_click: int = 6) -> bool:
        """
        点掉结算页 / 失败页。
        这一页只点印章是关不掉的，必须点底部的「点击屏幕继续」；
        不点掉的话，后面的挑战会点到残留的结算页上。
        :return: 是否已经离开该页面
        """
        self.device.click_record_clear()
        for _ in range(max_click):
            self.screenshot()
            if O_CONTINUE.ocr(self.device.image, exact=True) == (0, 0, 0, 0):
                return True
            x, y = C_CONTINUE.coord()
            logger.info(f'Dismiss result page: click ({x}, {y})')
            self.device.click(x, y, control_name='SECRET_CONTINUE')
            self.device.sleep(1.0)
        self.screenshot()
        return O_CONTINUE.ocr(self.device.image, exact=True) == (0, 0, 0, 0)

    def is_defeat_battle(self) -> bool:
        """
        当前结算画面是不是「失败」。
        I_WIN（红色印章）和 I_FALSE（深色印章）只有颜色不同，归一化模板匹配会互相误判，
        所以先匹配 I_FALSE，再看命中区域的颜色：偏红=胜利，偏暗/紫=失败。
        """
        if not self.appear(self.I_FALSE):
            return False
        x, y, w, h = self.I_FALSE.roi_front
        image = self.device.image
        area = image[y + h // 4:y + 3 * h // 4, x + w // 4:x + 3 * w // 4]
        if area.size == 0:
            return False
        r = float(area[..., 0].mean())
        g = float(area[..., 1].mean())
        b = float(area[..., 2].mean())
        logger.info(f'Result stamp color: R={r:.0f} G={g:.0f} B={b:.0f}')
        return not (r > g + 40 and r > b + 40)

    def ocr_list_items(self):
        """识别详情页左侧层数列表里的文字（相对坐标 + ROI 偏移）。"""
        items = []
        for result in self.O_SE_LIST.detect_and_ocr(self.device.image, logDisplay=False):
            x, y = int(result.box[0, 0]), int(result.box[0, 1])
            items.append((x + self.O_SE_LIST.roi[0], y + self.O_SE_LIST.roi[1], result.ocr_text))
        return items

    def scroll_list(self, up: bool = True) -> bool:
        """向上/向下滚动层数列表，返回画面是否发生变化。"""
        self.screenshot()
        before = self.device.image.copy()
        duration = random.uniform(0.5, 0.7)
        if up:
            self.device.swipe((330, 620), (330, 320), duration=duration, control_name='SECRET_SCROLL')
        else:
            self.device.swipe((330, 320), (330, 620), duration=duration, control_name='SECRET_SCROLL_BACK')
        self.pause(1.0, 1.5)
        self.screenshot()
        if before.shape != self.device.image.shape:
            return True
        return abs(before.astype('int16') - self.device.image.astype('int16')).mean() > 1.0

    # OCR 常见错字 → 标准名
    TITLE_FIX = {
        '红叶的羁绰': '红叶的羁绊',
        '晓武浪升': '骁武浪升',
        '遗鸦泣咒': '溃鸦泣咒',
        '狐生百魁': '狐生百魅',
    }

    def resolve_start_zone(self, start_zone) -> tuple:
        """配置值 → (0-based index, 标准副本名)."""
        value = getattr(start_zone, 'value', start_zone)
        text = str(value)
        idx = self.ZONE_INDEX.get(text)
        if idx is None and '·' in text:
            idx = self.ZONE_INDEX.get(text.split('·', 1)[1])
        if idx is None:
            idx = 0
            logger.warning(f'Unknown start_zone={text!r}, fallback to first')
        return idx, ZONE_NAMES[idx]

    def normalize_zone_title(self, text: str) -> str:
        t = (text or '').strip().replace(' ', '').replace('$', '').replace('?', '')
        if not t or t in {'最新', '新'}:
            return ''
        if len(t) < 3 or len(t) > 8 or '·' in t:
            return ''
        if t[0] in '壹贰叁肆伍陆柒捌玖拾':
            return ''
        return self.TITLE_FIX.get(t, t)

    def ocr_card_items(self):
        """识别秘闻副本列表里的文字（绝对坐标）。"""
        items = []
        for result in self.O_SE_CARDS.detect_and_ocr(self.device.image, logDisplay=False):
            x, y = int(result.box[0, 0]), int(result.box[0, 1])
            items.append((x + self.O_SE_CARDS.roi[0],
                          y + self.O_SE_CARDS.roi[1],
                          (result.ocr_text or '').strip()))
        return items

    def card_title_at(self, items, ax: int, ay: int):
        """取某个卡片位置上的类型名（标题在卡片中心上方，副标题带「·」）。"""
        low, high = ay + self.TITLE_Y_OFFSET[0], ay + self.TITLE_Y_OFFSET[1]
        best = None
        for x, y, text in items:
            title = self.normalize_zone_title(text)
            if not title:
                continue
            if not (low < y < high):
                continue
            if abs(x - (ax - 60)) > 170:
                continue
            if best is None or y < best[1]:
                best = (title, y)
        return best[0] if best else None

    @staticmethod
    def similar_title(a: str, b: str) -> bool:
        """OCR 会有抖动，用相似度比较类型名。"""
        if not a or not b:
            return False
        if a == b or a in b or b in a:
            return True
        return difflib.SequenceMatcher(None, a, b).ratio() >= 0.6

    def screen_zone_titles(self) -> list:
        items = self.ocr_card_items()
        return [self.card_title_at(items, ax, ay) for ax, ay in self.ZONE_CARDS]

    # 列表滑动：太快时卡片未对齐锚点，OCR 会漏卡/错序（「第几个」就不稳）
    LIST_SWIPE_DURATION = 1.0
    LIST_SCROLL_PAUSE = (1.2, 1.8)

    def scroll_to_top(self) -> None:
        """把秘闻副本列表滚回顶部（连续两次画面不变才认定到顶）。"""
        stable = 0
        for _ in range(self.MAX_SCROLL_STEPS):
            self.device.click_record_clear()
            self.screenshot()
            before = self.device.image.copy()
            self.device.swipe((300, 450), (300, 600), duration=self.LIST_SWIPE_DURATION,
                             control_name='SECRET_LIST_UP')
            self.pause(*self.LIST_SCROLL_PAUSE)
            self.screenshot()
            if abs(before.astype('int16') - self.device.image.astype('int16')).mean() < 1.0:
                stable += 1
                if stable >= 2:
                    return
            else:
                stable = 0

    def scroll_zone_list(self, down: bool = True) -> bool:
        """
        滚动秘闻副本列表，返回画面是否发生变化。
        步长取半行，保证每一行都会有个位置正对卡片锚点（否则 OCR 取不到标题）。
        """
        self.device.click_record_clear()
        self.screenshot()
        before = self.device.image.copy()
        if down:
            self.device.swipe((300, 600), (300, 450), duration=self.LIST_SWIPE_DURATION,
                             control_name='SECRET_LIST_DOWN')
        else:
            self.device.swipe((300, 450), (300, 600), duration=self.LIST_SWIPE_DURATION,
                             control_name='SECRET_LIST_UP')
        self.pause(*self.LIST_SCROLL_PAUSE)
        self.screenshot()
        if before.shape != self.device.image.shape:
            return True
        return abs(before.astype('int16') - self.device.image.astype('int16')).mean() > 1.0

    def select_start_layer(self, layer: str) -> bool:
        """
        在详情页左侧层数列表里点选指定层（壹/贰/…）。
        该层未解锁或者找不到时不点，交给游戏默认选中的最新层。
        :return: 是否选中了
        """
        if layer not in self.START_LAYERS:
            return False
        # 先回到列表顶部
        for _ in range(3):
            if not self.scroll_list(up=False):
                break
        self.device.click_record_clear()
        for _ in range(5):
            self.screenshot()
            for x, y, text in self.ocr_list_items():
                if text.startswith(layer):
                    logger.info(f'Select layer {layer} at ({x}, {y})')
                    self.device.click(x=x, y=y + 45, control_name='SECRET_LAYER')
                    self.pause(0.8, 1.4)
                    return True
            if not self.scroll_list(up=True):
                break
        logger.warning(f'Layer {layer} not found (locked?), use the latest layer instead')
        return False

    def next_layer_name(self, layer) -> str | None:
        """给定当前层名，返回下一层；已是拾或不识别则返回 None。"""
        name = getattr(layer, 'value', layer)
        if not name or name not in self.START_LAYERS:
            return None
        idx = self.START_LAYERS.index(name)
        if idx >= len(self.START_LAYERS) - 1:
            return None
        return self.START_LAYERS[idx + 1]

    def challenge_zone_until_fail(self, start_layer=None) -> None:
        """
        在当前副本详情页内连打：从 start_layer（或游戏当前层）起，
        打赢就继续打下一层，直到第一次失败或无法再挑战，再交给外层切下一个副本。
        """
        layer = getattr(start_layer, 'value', start_layer) if start_layer is not None else None
        if layer == '最新层':
            layer = None
        for battle_i in range(1, self.MAX_LAYER_BATTLES + 1):
            logger.info(f'Zone battle #{battle_i}, layer={layer or "最新层"}')
            success = self.challenge_once(start_layer=layer)
            if not success:
                logger.info('Stop this zone: first defeat or no challengeable layer')
                return
            nxt = self.next_layer_name(layer) if layer else None
            if layer and nxt is None:
                logger.info('Cleared layer 拾, switch to next zone')
                return
            layer = nxt
            self.pause(1.0, 2.0)
            self.screenshot()
            if self.is_on_continue_page():
                self.dismiss_continue_page()
                self.pause(0.8, 1.4)
                self.screenshot()
            for _ in range(8):
                if self.appear(self.I_SE_FIRE):
                    break
                if self.skip_dialog() or self.handle_popup():
                    self.pause(0.6, 1.0)
                    self.screenshot()
                    continue
                break
            if not self.appear(self.I_SE_FIRE):
                logger.info('No challenge button after win, switch to next zone')
                return
        logger.warning('Reached max layer battles in one zone, switch to next zone')

    def challenge_once(self, start_layer=None) -> bool:
        """
        在秘闻副本详情页点「挑战」打一场。
        默认打游戏选中的「最新可挑战的一层」；配置了起始层数时先点选那一层。
        :return: 是否打赢
        """
        self.screenshot()
        # 上一场残留的结算页/失败页要先点掉，否则挑战会点在它上面
        if self.is_on_continue_page():
            logger.warning('Result page of last battle is still open, dismiss it first')
            self.dismiss_continue_page()
            self.pause(0.8, 1.4)
            self.screenshot()
        if start_layer is not None:
            layer = getattr(start_layer, 'value', start_layer)
            if layer in self.START_LAYERS:
                self.select_start_layer(layer)
                self.pause(0.8, 1.4)
                self.screenshot()
        if not self.appear(self.I_SE_FIRE):
            if self.skip_dialog() or self.handle_popup():
                self.pause(0.8, 1.4)
                self.screenshot()
        if not self.appear(self.I_SE_FIRE):
            logger.warning('No challenge button in this secret zone, skip')
            return False
        # 点挑战：点完要确认已经离开详情页（进入准备界面/战斗），否则重试
        opened = False
        for _ in range(3):
            self.screenshot()
            if not self.appear(self.I_SE_FIRE):
                opened = True
                break
            self.click(self.I_SE_FIRE, interval=1.5)
            self.pause(1.2, 2.0)
            self.screenshot()
            if self.skip_dialog():
                self.pause(0.8, 1.2)
                self.screenshot()
            if (self.appear(self.I_PREPARE_HIGHLIGHT)
                    or self.is_in_real_battle(False)
                    or not self.appear(self.I_SE_FIRE)):
                opened = True
                break
        if not opened:
            logger.warning('Challenge button does not open the battle, skip this zone')
            return False
        success = self.run_general_battle(self.battle_config)
        logger.info(f'Secret zone battle result: {success}')
        return success

    def back_to_zone_list(self) -> bool:
        """
        从详情页或战斗结算页退回秘闻副本列表。
        :return: 是否回到列表页
        """
        timeout = Timer(40).start()
        while 1:
            self.screenshot()
            if self.appear(self.I_CHECK_SECRET_ZONES):
                return True
            if timeout.reached():
                logger.warning('Failed to go back to secret zone list')
                return False
            if self.skip_dialog():
                continue
            if self.handle_popup():
                continue
            # 结算页/失败页：点「点击屏幕继续」
            if self.is_on_continue_page():
                self.dismiss_continue_page()
                continue
            if self.appear_then_click(self.I_REWARD, interval=1.5):
                continue
            if self.appear_then_click(self.I_WIN, interval=1.5):
                continue
            if self.appear_then_click(self.I_UI_BACK_RED, interval=1.5):
                continue
            self.pause(0.4, 0.8)

    def run_legacy(self):
        """旧版界面（有「排行」与「未通关」）的流程，保留备用。"""
        secret: Secret = self.config.secret
        con = secret.secret_config
        self.goto_page(page_secret_zones)

        # 进入
        success = True
        self.ui_click(self.I_SE_ENTER, self.I_SE_FIRE)
        time.sleep(1)  # 有一个很傻逼的动画
        self.screenshot()
        if not self.appear(self.I_SE_PLACEMENT):
            logger.warning('Unsuccessful entry. You must have entered the secret zone before.')
            success = False

        # 开始
        logger.info('Start secret zone')
        first_battle = True
        while 1:
            self.screenshot()
            if not success:
                logger.warning('Secret zone failed to enter, skip')
                break
            if not self.appear(self.I_SE_FIRE):
                continue
            if self.appear(self.I_SE_FINISHED_1):
                logger.info('Secret zone finished')
                break
            layer = self.find_battle()
            logger.info(f'Current layer: {layer}')
            if not layer:
                if self.appear(WeeklyTriflesAssets.I_WT_SE_SHARE):
                    logger.warning('You have completed the weekly trifles, skip')
                    self.ui_click(self.I_UI_BACK_BLUE, stop=self.I_UI_BACK_YELLOW)
                    break
                text = self.O_SE_TOTAL_TIME.ocr_single(self.device.image)
                if '尚未' not in text:
                    logger.warning('You have completed the weekly trifles, skip')
                    self.ui_click(self.I_UI_BACK_BLUE, stop=self.I_UI_BACK_YELLOW)
                    break
                continue
            if layer >= 6:
                first_battle = False
            if first_battle and layer <= 5:
                first_battle = False
                buff = []
                if con.secret_gold_50:
                    buff.append(BuffClass.GOLD_50)
                if con.secret_gold_100:
                    buff.append(BuffClass.GOLD_100)
                if buff is []:
                    buff = None
                self.click_battle()
                success = self.run_general_battle(self.battle_config, buff=buff)
                continue
            if not first_battle and layer == 6:
                # 第六次关闭加成，但是发现没有这个接口。。。！！！居然没有注意到
                buff = []
                if con.secret_gold_50:
                    buff.append(BuffClass.GOLD_50_CLOSE)
                if con.secret_gold_100:
                    buff.append(BuffClass.GOLD_100_CLOSE)
                if buff is []:
                    buff = None
                self.click_battle()
                success = self.run_general_battle(self.battle_config, buff=buff)
                continue
            elif not first_battle and layer == 9 and con.layer_9:
                self.click_battle()
                success = self.run_general_battle(self.battle_config)
                continue
            elif not first_battle and layer == 10 and con.layer_10:
                self.click_battle()
                success = self.run_general_battle(self.battle_config)
                break
            elif not first_battle:
                # 其他层
                self.click_battle()
                success = self.run_general_battle(self.battle_config)
                continue

        self.ui_click(self.I_UI_BACK_BLUE, self.I_UI_BACK_YELLOW)
        self.ui_click(self.I_UI_BACK_YELLOW, self.I_CHECK_MAIN)
        self.goto_page(page_main)
        if con.secret_gold_50 or con.secret_gold_100:
            self.open_buff()
            if con.secret_gold_50:
                self.gold_50(False)
            if con.secret_gold_100:
                self.gold_100(False)
            self.close_buff()
        self.set_next_run(task='Secret', success=True, finish=True)
        raise TaskEnd('Secret')

    def find_battle(self, screenshot: bool = False) -> int or None:
        """
        自动寻找挑战的层数并且选定 , 找不到会向下划一点
        :return: 如果找得到返回层数，找不到返回None
        """

        def set_layer_roi(ocr_target: RuleOcr, roi: tuple):
            ocr_target.roi[0] = int(roi[0]) - 225
            ocr_target.roi[1] = int(roi[1]) - 40

        def check_layer(ocr_target: RuleOcr, roi=None) -> int or None:
            #
            # 手动留了一个bug： 即使匹配到了未通关 但是在判断层数的时候还是会先判断第一个是什么的
            level = ocr_target.ocr(self.device.image)
            if not isinstance(level, str):
                logger.warning(f'OCR failed, try again {level}')
            level = level.replace('·', '').replace(' ', '').replace('。', '').replace('武', '贰')
            if level not in self.lay_list and roi:
                print(roi)
                print(ocr_target.roi)
                set_layer_roi(ocr_target, roi)
                self.screenshot()
                level = ocr_target.ocr(self.device.image)
            if level not in self.lay_list:
                return None
            try:
                return self.match_layer[level]
            except KeyError:
                logger.warning(f'OCR failed, try again {level}')
                return None

        def confirm_layer(ocr_target: RuleOcr, roi=None) -> int or None:
            """
            检查层数， 启用函数check_layer
            :param ocr_target:
            :param roi:
            :return:
            """
            ocr_target.roi[0] = int(roi[0]) - 118
            ocr_target.roi[1] = int(roi[1]) + 37
            # print(f'检测到的未通过ROI: {roi}')
            # print(f'检测到的勾玉数量ROI: {ocr_target.roi}')
            jade_num = ocr_target.ocr(self.device.image)
            if isinstance(jade_num, str):
                logger.warning(f'OCR failed, try again {jade_num}')
                return None
            elif not isinstance(jade_num, int):
                logger.warning(f'OCR failed, try again {jade_num}')
                return None
            if jade_num < 7:
                # 第一个的时候可能是没有检测到
                gold_number = self.O_SE_GOLD.ocr(self.device.image)
                if isinstance(gold_number, int) and (gold_number == 10000 or gold_number == 18000):
                    logger.info(f'No find jade number, but find gold number {gold_number}')
                    return 1
                return None
            elif jade_num > 70:
                logger.warning(f'OCR failed, try again {jade_num}')
                return None
            # 勾玉数量 = 层数 * 7
            try:
                lr = jade_num // 7
                return lr
            except TypeError:
                logger.warning(f'OCR failed, try again {jade_num}')
                return None

        if screenshot:
            self.screenshot()
        if self.appear(self.I_CHAT_CLOSE_BUTTON):
            self.ui_click_until_disappear(self.I_CHAT_CLOSE_BUTTON, interval=2)
        text_pos = self.O_SE_NO_PASS.ocr(self.device.image)
        if text_pos != (0, 0, 0, 0):
            # 如果能找得到 未通关 ，那可以挑战
            layer = confirm_layer(self.O_SE_JADE, text_pos)
            if layer:
                self.C_SE_CLICK_LAYER.roi_front = text_pos
                self.click(self.C_SE_CLICK_LAYER, interval=1)
                return layer
            else:
                return None

        else:
            # 如果不是就向下滑动，继续找或者是判断
            last_text_pos = self.O_SE_NO_PASS_LAST.ocr(self.device.image)
            if last_text_pos != (0, 0, 0, 0):
                # 如果是后面找得到
                layer = confirm_layer(self.O_SE_JADE, last_text_pos)

                # 有个bug 十层的发现不了
                if not layer and last_text_pos[1] > 520:
                    layer = 10

                if layer:
                    self.C_SE_CLICK_LAYER.roi_front = last_text_pos
                    self.click(self.C_SE_CLICK_LAYER, interval=1)
                    return layer
                else:
                    return None

            else:
                # 如果不是就一直滑动
                self.swipe(self.S_SE_DOWN_SEIPE, interval=3)
                time.sleep(2)

    def click_battle(self):
        while 1:
            self.screenshot()
            if not self.appear(self.I_SE_FIRE):
                break
            if self.appear_then_click(self.I_SE_FIRE, interval=1):
                continue

    def battle_wait(self, random_click_swipt_enable: bool) -> bool:
        # 重写
        self.device.stuck_record_add('BATTLE_STATUS_S')
        self.device.click_record_clear()
        # 战斗过程 随机点击和滑动 防封
        logger.info("Start battle process")
        timeout = Timer(180).start()
        started = False
        while 1:
            self.screenshot()
            if timeout.reached():
                logger.warning('Battle timeout, maybe the battle never started')
                return False
            if self.is_in_real_battle(False):
                started = True
            # 失败要先判：I_WIN 和 I_FALSE 只是印章颜色不同，模板匹配会互相误判
            if self.is_defeat_battle():
                logger.warning('False battle')
                # 失败页要底部「点击屏幕继续」才关得掉，光点印章没用
                self.dismiss_continue_page()
                self.ui_click_until_disappear(self.I_FALSE)
                return False
            if self.appear(self.I_SE_BATTLE_WIN):
                logger.info('Win battle')
                self.ui_click_until_disappear(self.I_SE_BATTLE_WIN, interval=2)
                self.dismiss_continue_page()
                return True
            if self.appear_then_click(self.I_WIN, interval=1):
                continue
            if self.appear(self.I_REWARD):
                logger.info('Win battle')
                self.ui_click_until_disappear(self.I_REWARD)
                self.dismiss_continue_page()
                return True
            # 还没开打：可能停在准备界面（点准备），也可能在放剧情（优先跳过）
            if self.appear_then_click(self.I_PREPARE_HIGHLIGHT, interval=1.5):
                continue
            if not started and self.skip_dialog():
                continue

    def check_time(self) -> None:
        """
        周一早上不能打
        @return:
        """
        time_now = datetime.now()
        if time_now.weekday() == 0 and time_now.hour < 8:
            self.set_next_run(task='Secret',
                              finish=True,
                              target=time_now.replace(hour=9, minute=0, second=0, microsecond=0))
            raise TaskEnd('Secret')


if __name__ == '__main__':
    from module.config.config import Config
    from module.device.device import Device

    c = Config('oas1')
    d = Device(c)
    t = ScriptTask(c, d)
    t.screenshot()

    t.run()
    # t.find_battle(False)

