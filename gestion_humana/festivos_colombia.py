"""Festivos nacionales de Colombia: Ley 51 de 1983 y Ley 2578 de 2026.

Calendario local determinista; no requiere internet ni actualizarlo cada enero.
Fuente: https://www.funcionpublica.gov.co/eva/gestornormativo/norma.php?i=4954
Fuente adicional: https://normograma.mintic.gov.co/mintic/compilacion/docs/circular_mintic_0023_2026.htm
El descanso de las fiestas trasladables y las tres relativas a Pascua
se lleva al lunes siguiente (se conserva si ya es lunes). No agrega fechas
conmemorativas, descansos de empresa ni domingos como festivos nacionales.
"""
from datetime import date,timedelta
from functools import lru_cache

VERSION_CALENDARIO='CO-ley51-y-2578-2026-v1'


def _pascua(anio):
    # Cómputo gregoriano de Meeus/Jones/Butcher.
    a=anio%19;b=anio//100;c=anio%100
    d=b//4;e=b%4;f=(b+8)//25;g=(b-f+1)//3
    h=(19*a+b-d-g+15)%30;i=c//4;k=c%4
    l=(32+2*e+2*i-h-k)%7;m=(a+11*h+22*l)//451
    x=h+l-7*m+114
    return date(anio,x//31,x%31+1)


def _lunes(fecha):
    return fecha+timedelta(days=(-fecha.weekday())%7)


@lru_cache(maxsize=64)
def festivos_colombia(anio):
    if type(anio) is not int or not 1583<=anio<=9999:
        raise ValueError('El calendario colombiano requiere un año gregoriano entre 1583 y 9999.')
    f={date(anio,mes,dia) for mes,dia in ((1,1),(5,1),(7,20),(8,7),(12,8),(12,25))}
    f.update(_lunes(date(anio,mes,dia)) for mes,dia in ((1,6),(3,19),(6,29),(8,15),(10,12),(11,1),(11,11)))
    # Ley 2578 de 2026, art. 6, vigente desde junio de 2026.
    # El descanso del 9 de julio se traslada al lunes conforme a la Ley 51.
    if anio>=2026:f.add(_lunes(date(anio,7,9)))
    pascua=_pascua(anio)
    f.update((pascua-timedelta(days=3),pascua-timedelta(days=2)))
    f.update(_lunes(pascua+timedelta(days=n)) for n in (39,60,68))
    return frozenset(f)


def festivos_periodo(entrada,salida,adicionales=()):
    """Conserva adicionales de versiones históricas; no altera sus snapshots."""
    if salida<entrada:raise ValueError('Período de calendario inválido.')
    f=set(adicionales)
    for anio in range(entrada.year,salida.year+1):
        f.update(d.isoformat() for d in festivos_colombia(anio))
    return f
