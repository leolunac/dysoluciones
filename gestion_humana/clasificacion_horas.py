"""Clasificación operativa en hora local. No calcula nómina ni cobros comerciales."""
from datetime import datetime, time, timedelta

REGLA = 'horarios-confirmados-2026-12-v2'


def clasificar_horas(entrada, salida, contexto, festivos=()):
    if contexto not in ('NORMAL', 'CONTINUA', 'LLAMADO'):
        raise ValueError('Seleccione Normal, Emergencia u Horario extendido.')
    if entrada.tzinfo is not None or salida.tzinfo is not None:
        raise ValueError('Utilice fechas y horas locales sin zona horaria.')
    segundos = (salida - entrada).total_seconds()
    if segundos <= 0 or segundos > 86400:
        raise ValueError('La salida debe ser posterior a la entrada y el servicio no debe superar 24 horas.')
    if entrada.second or entrada.microsecond or salida.second or salida.microsecond:
        raise ValueError('Registre horas con precisión de minutos.')
    festivos = set(festivos)
    tramos = []
    cursor = entrada
    while cursor < salida:
        dia = cursor.date()
        siguiente = datetime.combine(dia + timedelta(days=1), time.min)
        limite = min(siguiente, salida)
        cortes = [cursor, limite]
        normal = dia.weekday() < 5 and dia not in festivos
        apertura = datetime.combine(dia, time(7))
        cierre = datetime.combine(dia, time(16, 0) if dia.weekday() == 4 else time(16, 30))
        if normal and contexto in ('NORMAL', 'CONTINUA'):
            cortes += [x for x in (apertura, cierre) if cursor < x < limite]
        cortes.sort()
        for inicio, fin in zip(cortes, cortes[1:]):
            tipo = 'EMERGENCIA' if contexto == 'LLAMADO' else (
                'NORMAL' if normal and apertura <= inicio < cierre else 'EXTENDIDO')
            minutos = int((fin - inicio).total_seconds() // 60)
            tramos.append({'entrada': inicio.isoformat(timespec='minutes'),
                           'salida': fin.isoformat(timespec='minutes'),
                           'tipo': tipo, 'minutos': minutos})
        cursor = limite
    totales = {tipo: sum(t['minutos'] for t in tramos if t['tipo'] == tipo)
               for tipo in ('NORMAL', 'EXTENDIDO', 'EMERGENCIA')}
    if contexto == 'NORMAL' and totales['EXTENDIDO']:
        raise ValueError('Las horas verificadas están fuera de la jornada normal. Revise los horarios o seleccione Horario extendido o Emergencia según corresponda.')
    # El mínimo se reconoce una vez por informe, nunca por franja ni por día.
    reconocidos = max(120, totales['EMERGENCIA']) if contexto == 'LLAMADO' else 0
    return {'regla': REGLA, 'tramos': tramos, 'minutos': totales,
            'minutos_reales': int(segundos // 60),
            'minutos_emergencia_reconocidos': reconocidos,
            'festivos_verificados': sorted(d.isoformat() for d in festivos)}
