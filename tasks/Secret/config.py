# This Python file uses the following encoding: utf-8
# @author runhey
# github https://github.com/runhey
from enum import Enum
from pydantic import BaseModel, Field, field_validator

from tasks.Component.config_scheduler import Scheduler as BaseScheduler
from tasks.Component.config_base import ConfigBase, TimeDelta
from tasks.Component.GeneralBattle.config_general_battle import GeneralBattleConfig
from tasks.Component.SwitchSoul.switch_soul_config import SwitchSoulConfig
from tasks.Secret.zone_list import ZONE_LABELS, ZONE_ORDINALS, ZONE_NAMES


class StartZone(str, Enum):
    """从列表里的第几个类型开始遍历（展示：第几个·副本名）"""
    Z01 = ZONE_LABELS[0]
    Z02 = ZONE_LABELS[1]
    Z03 = ZONE_LABELS[2]
    Z04 = ZONE_LABELS[3]
    Z05 = ZONE_LABELS[4]
    Z06 = ZONE_LABELS[5]
    Z07 = ZONE_LABELS[6]
    Z08 = ZONE_LABELS[7]
    Z09 = ZONE_LABELS[8]
    Z10 = ZONE_LABELS[9]
    Z11 = ZONE_LABELS[10]
    Z12 = ZONE_LABELS[11]
    Z13 = ZONE_LABELS[12]
    Z14 = ZONE_LABELS[13]
    Z15 = ZONE_LABELS[14]
    Z16 = ZONE_LABELS[15]
    Z17 = ZONE_LABELS[16]
    Z18 = ZONE_LABELS[17]
    Z19 = ZONE_LABELS[18]
    Z20 = ZONE_LABELS[19]
    Z21 = ZONE_LABELS[20]
    Z22 = ZONE_LABELS[21]
    Z23 = ZONE_LABELS[22]
    Z24 = ZONE_LABELS[23]
    Z25 = ZONE_LABELS[24]
    Z26 = ZONE_LABELS[25]
    Z27 = ZONE_LABELS[26]
    Z28 = ZONE_LABELS[27]
    Z29 = ZONE_LABELS[28]
    Z30 = ZONE_LABELS[29]
    Z31 = ZONE_LABELS[30]
    Z32 = ZONE_LABELS[31]
    Z33 = ZONE_LABELS[32]
    Z34 = ZONE_LABELS[33]
    Z35 = ZONE_LABELS[34]
    Z36 = ZONE_LABELS[35]
    Z37 = ZONE_LABELS[36]
    Z38 = ZONE_LABELS[37]


class StartLayer(str, Enum):
    """起始类型打哪一层：默认打该类型最新可挑战的那一层"""
    LATEST = '最新层'
    ONE = '壹'
    TWO = '贰'
    THREE = '叁'
    FOUR = '肆'
    FIVE = '伍'
    SIX = '陆'
    SEVEN = '柒'
    EIGHT = '捌'
    NINE = '玖'
    TEN = '拾'


class Scheduler(BaseScheduler):
    success_interval: TimeDelta = Field(default=TimeDelta(days=7), description='success_interval_help')
    failure_interval: TimeDelta = Field(default=TimeDelta(days=7), description='failure_interval_help')


def _coerce_start_zone(value):
    """兼容旧配置「第九个」→「第九个·蚕食之蛊」."""
    if value is None or isinstance(value, StartZone):
        return value
    text = str(value)
    if text in {z.value for z in StartZone}:
        return text
    if text in ZONE_ORDINALS:
        return ZONE_LABELS[ZONE_ORDINALS.index(text)]
    if text in ZONE_NAMES:
        return ZONE_LABELS[ZONE_NAMES.index(text)]
    if '·' in text:
        name = text.split('·', 1)[1]
        if name in ZONE_NAMES:
            return ZONE_LABELS[ZONE_NAMES.index(name)]
    return text


class SecretConfig(BaseModel):
    start_zone: StartZone = Field(default=StartZone.Z01, title='起始类型', description='secret_start_zone_help')
    start_layer: StartLayer = Field(default=StartLayer.LATEST, title='起始层数', description='secret_start_layer_help')
    secret_gold_50: bool = Field(title='Secret Gold 50', default=False, description='secret_gold_50_help')
    secret_gold_100: bool = Field(title='Secret Gold 100', default=False, description='secret_gold_100_help')
    layer_10: bool = Field(title='layer_10', default=False, description='layer_10_help')
    layer_9: bool = Field(default=False, title='layer_9', description='layer_9_help')

    @field_validator('start_zone', mode='before')
    @classmethod
    def _migrate_start_zone(cls, v):
        return _coerce_start_zone(v)


class Secret(ConfigBase):
    scheduler: Scheduler = Field(default_factory=Scheduler)
    secret_config: SecretConfig = Field(default_factory=SecretConfig)
    general_battle: GeneralBattleConfig = Field(default_factory=GeneralBattleConfig)
    switch_soul: SwitchSoulConfig = Field(default_factory=SwitchSoulConfig)
