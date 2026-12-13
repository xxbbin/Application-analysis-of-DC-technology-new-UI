"""资金回收系数与最大负荷损耗小时数。"""

from math import expm1, log1p


def capital_recovery_factor(discount_rate: float, life_years: int) -> float:
    if discount_rate < 0 or life_years <= 0:
        raise ValueError("折现率须非负，设备寿命须为正")
    if discount_rate == 0:
        return 1 / life_years
    return discount_rate / -expm1(-life_years * log1p(discount_rate))


def max_loss_hours(t_max_hours: float) -> float:
    """V8 最大负荷损耗小时数 τ_max。"""
    if not 0 < t_max_hours <= 8760:
        raise ValueError("最大负荷利用小时须在 (0, 8760] 范围内")
    return (0.124 + t_max_hours / 10000) ** 2 * 8760


def energy_cost_wan(power_mw: float, hours: float, price_yuan_per_kwh: float) -> float:
    return 0.1 * power_mw * hours * price_yuan_per_kwh
