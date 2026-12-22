"""Fórmula interna confirmada por el usuario. No emite pagos ni facturas."""
from decimal import Decimal, ROUND_HALF_UP, localcontext


def calcular_pago_extendido(minutos, salario=None, soporte=''):
    if isinstance(minutos, bool) or not isinstance(minutos, int) or minutos < 0:
        raise ValueError('Los minutos extendidos deben ser un entero no negativo.')
    resultado = {'regla': 'extendido-salario-210-1.25-v1', 'divisor': '210',
        'factor': '1.25', 'minutos': minutos, 'moneda': 'COP', 'soporte': soporte}
    if not minutos:
        return dict(resultado, estado='NO_APLICA')
    if salario is None:
        return dict(resultado, estado='PENDIENTE_SALARIO')
    salario = Decimal(str(salario))
    if not salario.is_finite() or salario <= 0:
        raise ValueError('El sueldo mensual debe ser mayor que cero.')
    if not soporte.strip():
        raise ValueError('Indique el soporte del sueldo utilizado.')
    with localcontext() as contexto:
        contexto.prec = 28
        hora = salario / Decimal('210') * Decimal('1.25')
        horas = Decimal(minutos) / Decimal('60')
        total = (hora * horas).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        return dict(resultado, estado='CALCULADO', salario_mensual=str(salario),
            horas=str(horas), valor_hora=str(hora.quantize(Decimal('0.000001'), rounding=ROUND_HALF_UP)),
            total=str(total))
