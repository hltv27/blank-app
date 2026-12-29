"""
Claw Agent v8.0 — Relógio do scan
Decide quando correr o scan de pares e quando avisar que ele deixou de correr.

Existe à parte do main.py para se poder testar sem rede nem credenciais.
"""
from datetime import datetime


def slot_scan(agora: datetime, alinhamento_min: int, tolerancia_min: int):
    """Identificador do scan devido neste instante, ou None se não houver.

    Inclui a data e a hora. Guardar só o minuto fazia com que, a partir de
    SCAN_ALIGN_MIN=60, o minuto fosse sempre 0 e o scan nunca se repetisse.
    A tolerância evita perder a hora se o ciclo anterior passar do minuto 0.
    """
    atraso = agora.minute % alinhamento_min
    if atraso >= tolerancia_min:
        return None
    return (agora.date().isoformat(), agora.hour, agora.minute - atraso)


class VigiaScan:
    """Regista o último scan válido e diz quando é preciso dar o alarme."""

    def __init__(self, agora_ts: float, limite_h: float):
        self.limite_s     = limite_h * 3600
        self.ultimo_ok    = agora_ts   # arranque conta como referência
        self.ultimo_aviso = 0.0

    def ok(self, agora_ts: float):
        """Scan correu, ou não correu por um motivo legítimo (sessão, CB, limite)."""
        self.ultimo_ok = agora_ts

    def deve_avisar(self, agora_ts: float) -> bool:
        """True no máximo uma vez por período de `limite_h`."""
        if agora_ts - self.ultimo_ok < self.limite_s:
            return False
        if agora_ts - self.ultimo_aviso < self.limite_s:
            return False
        self.ultimo_aviso = agora_ts
        return True
