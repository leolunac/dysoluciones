"""Reglas comerciales de la empresa, separadas de la nómina laboral."""
from collections import defaultdict
from datetime import datetime, timedelta, time
from decimal import Decimal, ROUND_CEILING, ROUND_HALF_UP

TARIFAS = {
    'normal': ('Hora de técnico en jornada normal', '20512'),
    'bomba': ('Hora de reparación de bomba', '21000'),
    'tablero': ('Hora de trabajo en tablero', '25000'),
    'extra': ('Hora adicional entre semana', '30000'),
    'sabado_dia': ('Hora adicional sábado día', '32634'),
    'sabado_noche': ('Hora adicional sábado noche', '37483'),
    'festivo_dia': ('Hora domingo / festivo día', '40393'),
    'festivo_noche': ('Hora domingo / festivo noche', '45343'),
    'aux_semana': ('Auxilio entre semana después del corte', '23000'),
    'aux_sabado': ('Auxilio sábado antes del corte', '28000'),
    'aux_especial': ('Auxilio sábado después del corte / domingo / festivo', '33000'),
    'vehiculo': ('Transporte: vehículo contratado', '100000'),
    'carro': ('Transporte: carro propio', '30000'),
    'moto': ('Transporte: moto del técnico', '15000'),
    'fuera': ('Transporte: carro propio fuera del área cercana', '90000'),
}
HORAS = tuple(list(TARIFAS)[:8])


def reglas_iniciales():
    return dict(tarifas={k: v for k, (_, v) in TARIFAS.items()},
        horarios={str(d): ['07:00', '16:30' if d < 4 else '16:00'] for d in range(5)},
        inicio_dia='06:00', inicio_noche='19:00', corte_aux_semana='19:00', corte_aux_sabado='18:00',
        redondeo='PROPORCIONAL', bloque_minutos=60, festivos=[], administracion='10', utilidad='50', iva='19')


def dinero(valor):
    return Decimal(valor).quantize(Decimal('.01'), rounding=ROUND_HALF_UP)


def tarifa_instante(instante, reglas):
    dia = instante.date()
    reloj = instante.time()
    diurno = time.fromisoformat(reglas['inicio_dia']) <= reloj < time.fromisoformat(reglas['inicio_noche'])
    if dia.weekday() == 6 or dia.isoformat() in reglas['festivos']:
        return 'festivo_dia' if diurno else 'festivo_noche'
    if dia.weekday() == 5:
        return 'sabado_dia' if diurno else 'sabado_noche'
    horario = reglas['horarios'].get(str(dia.weekday()))
    if horario and time.fromisoformat(horario[0]) <= reloj < time.fromisoformat(horario[1]):
        return 'normal'
    return 'extra'


def horas_por_tecnico(informes, reglas):
    """Redondea el total de cada técnico y reparte sin duplicar tiempo entre franjas."""
    grupos = defaultdict(lambda: defaultdict(Decimal))
    ultimas = {}
    intervalos = defaultdict(list)
    for informe in informes:
        if not informe.hora_llegada or not informe.hora_salida:
            raise ValueError(f'Complete el tiempo de {informe.numero_informe or informe.pk} antes de liquidar.')
        inicio = datetime.combine(informe.fecha, informe.hora_llegada)
        fin = datetime.combine(informe.fecha, informe.hora_salida)
        if fin < inicio:
            fin += timedelta(days=1)
        if fin == inicio:
            raise ValueError(f'El informe {informe.numero_informe or informe.pk} tiene duración cero; revise el tiempo original.')
        if any(inicio < b and fin > a for a,b in intervalos[informe.tecnico_id]):
            raise ValueError(f'Hay tiempos superpuestos para el mismo técnico en {informe.numero_informe or informe.pk}. Revise los informes antes de liquidar.')
        intervalos[informe.tecnico_id].append((inicio,fin))
        instante = inicio
        while instante < fin:
            siguiente = min(fin, instante.replace(second=0, microsecond=0) + timedelta(minutes=1))
            clave = tarifa_instante(instante, reglas)
            grupos[informe.tecnico_id][clave] += Decimal(str((siguiente-instante).total_seconds()))
            if informe.tecnico_id not in ultimas or siguiente > ultimas[informe.tecnico_id][0]:
                ultimas[informe.tecnico_id] = (siguiente, clave)
            instante = siguiente
    salida = []
    bloque_segundos = Decimal(reglas['bloque_minutos']) * 60
    bloque = bloque_segundos / 3600
    for tecnico, franjas in grupos.items():
        segundos = sum(franjas.values(), Decimal(0))
        total = (segundos / bloque_segundos).to_integral_value(rounding=ROUND_CEILING) * bloque
        if reglas['redondeo'] == 'POR_FRANJA':
            cantidades = {k: (v/bloque_segundos).to_integral_value(rounding=ROUND_CEILING)*bloque for k,v in franjas.items()}
        elif reglas['redondeo'] == 'ULTIMA':
            cantidades = {k: dinero(v/3600) for k,v in franjas.items()}
            ultima = ultimas[tecnico][1]
            cantidades[ultima] += total - sum(cantidades.values(), Decimal(0))
        else:
            cantidades = {k: dinero(total*v/segundos) for k,v in franjas.items()}
            ultima = ultimas[tecnico][1]
            cantidades[ultima] += total - sum(cantidades.values(), Decimal(0))
        for clave, real_franja in franjas.items():
            salida.append(dict(tecnico=tecnico, tarifa=clave, real=real_franja/3600,
                               cantidad=cantidades[clave], valor=Decimal(reglas['tarifas'][clave])))
    return salida
