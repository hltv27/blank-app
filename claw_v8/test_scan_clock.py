"""Testes do relógio do scan: python3 claw_v8/test_scan_clock.py"""
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from scan_clock import VigiaScan, slot_scan


def _scans(alinhamento, horas, passo_s=30, tolerancia=5):
    t = datetime(2026, 10, 10, 13, 7, tzinfo=timezone.utc)
    fim, ultimo, n = t + timedelta(hours=horas), None, 0
    while t < fim:
        slot = slot_scan(t, alinhamento, tolerancia)
        if slot is not None and slot != ultimo:
            ultimo, n = slot, n + 1
        t += timedelta(seconds=passo_s)
    return n


def test_um_scan_por_hora():
    assert _scans(60, 24 * 80) == 24 * 80


def test_alinhamento_15_min_continua_igual():
    assert _scans(15, 24) == 96


def test_ciclo_lento_nao_perde_a_hora():
    assert _scans(60, 48, passo_s=170) == 48


def test_fora_da_janela_nao_faz_scan():
    assert slot_scan(datetime(2026, 12, 29, 18, 5), 60, 5) is None


def test_mesma_hora_em_dias_diferentes():
    a = slot_scan(datetime(2026, 12, 29, 18, 0), 60, 5)
    b = slot_scan(datetime(2026, 12, 30, 18, 0), 60, 5)
    assert a != b


def test_alarme():
    v = VigiaScan(0, 3)
    assert not v.deve_avisar(2.9 * 3600)
    assert v.deve_avisar(3 * 3600)
    assert not v.deve_avisar(4 * 3600)      # não repete antes de 3h
    assert v.deve_avisar(6 * 3600)
    v.ok(6 * 3600)
    assert not v.deve_avisar(8 * 3600)


if __name__ == "__main__":
    for nome, fn in list(globals().items()):
        if nome.startswith("test_"):
            fn()
            print("OK", nome)
