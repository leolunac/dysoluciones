"""Reglas de empresa configuradas y congeladas por revisión. Hora local SIGOB."""
from datetime import datetime,time,timedelta,date
from decimal import Decimal,ROUND_HALF_UP,localcontext
from .parametros_liquidacion import validar_reglas
from .festivos_colombia import festivos_periodo,VERSION_CALENDARIO


def calcular_liquidacion(entrada,salida,contexto,parametro,salario=None,soporte=''):
    from .clasificacion_horas import clasificar_horas
    # Valida duración, precisión y zona antes de procesar cualquier tarifa.
    clasificar_horas(entrada,salida,'LLAMADO')
    if contexto not in ('NORMAL','CONTINUA','LLAMADO'):raise ValueError('Seleccione el tipo de atención.')
    if parametro is None:raise ValueError('Gerencia debe configurar los parámetros para la fecha de atención.')
    r=parametro.reglas;validar_reglas(r)
    festivos=festivos_periodo(entrada.date(),salida.date(),r['festivos']);tramos=[];cursor=entrada
    while cursor<salida:
        d=cursor.date();limite=min(salida,datetime.combine(d+timedelta(days=1),time.min))
        # Jornada y tarifa extendida vigentes en la FECHA DE ENTRADA, conservadas en el snapshot.
        normal=d.weekday()<5 and d.isoformat() not in festivos
        inicio=datetime.combine(d,time.fromisoformat(r['inicio_normal']))
        fin=datetime.combine(d,time.fromisoformat(r['fin_viernes'] if d.weekday()==4 else r['fin_lunes_jueves']))
        noche=datetime.combine(d,time.fromisoformat(r['inicio_nocturno']))
        cortes=sorted({cursor,limite,*[v for v in (inicio,fin,noche) if cursor<v<limite]})
        for a,b in zip(cortes,cortes[1:]):
            tipo='EMERGENCIA' if contexto=='LLAMADO' else 'NORMAL' if normal and inicio<=a<fin else 'EXTENDIDO'
            factor=None;franja='Normal'
            if tipo=='EXTENDIDO':
                if d.weekday()==6 or d.isoformat() in festivos:factor=r['factor_domingo_festivo'];franja='Domingo / festivo'
                elif d.weekday()==5:factor=r['factor_sabado'];franja='Sábado'
                elif a>=noche:factor=r['factor_nocturno'];franja='Nocturno'
                else:factor=r['factor_diurno'];franja='Diurno'
            tramos.append(dict(entrada=a.isoformat(timespec='minutes'),salida=b.isoformat(timespec='minutes'),tipo=tipo,minutos=int((b-a).total_seconds()//60),factor=factor,franja=franja))
        cursor=limite
    totales={t:sum(v['minutos'] for v in tramos if v['tipo']==t) for t in ('NORMAL','EXTENDIDO','EMERGENCIA')}
    if contexto=='NORMAL' and totales['EXTENDIDO']:raise ValueError('Hay tiempo fuera de la jornada normal. Revise el horario o seleccione Horario extendido o Emergencia.')
    resultado=dict(regla='liquidacion-parametrizada-festivos-co-v2',tramos=tramos,minutos=totales,minutos_reales=int((salida-entrada).total_seconds()//60),
        minutos_emergencia_reconocidos=max(r['minimo_emergencia'],totales['EMERGENCIA']) if contexto=='LLAMADO' else 0,
        festivos_verificados=sorted(d for d in festivos if entrada.date().isoformat()<=d<=salida.date().isoformat()),
        calendario_festivos=dict(pais='CO',version=VERSION_CALENDARIO,automatico=True),parametros_liquidacion=parametro.snapshot(),
        parametros_auxilio=dict(estado='CONFIGURADO',version=parametro.pk,valor=r['auxilio'],regla='PAREJAS_COMPLETAS',
            cantidad=r['emergencias_por_auxilio'],autorizado_por=parametro.creado_por.get_username(),fecha=parametro.creado.isoformat()))
    pago=dict(estado='NO_APLICA',moneda='COP',soporte=soporte)
    with localcontext() as ctx:
        ctx.prec=28
        if contexto=='LLAMADO':
            # Tarifa de entrada para toda la emergencia; mínimo una vez por informe.
            if entrada.weekday()==6 or entrada.date().isoformat() in festivos:clave='hora_especial';franja='Domingo / festivo'
            elif entrada.weekday()==5 and entrada.time()>=time.fromisoformat(r['cambio_sabado']):clave='hora_especial';franja='Sábado desde el corte'
            elif entrada.weekday()==5:clave='hora_sabado_dia';franja='Sábado antes del corte'
            else:clave='hora_semana';franja='Entre semana'
            tarifa=Decimal(r[clave]);minutos=resultado['minutos_emergencia_reconocidos']
            pago=dict(estado='CALCULADO',moneda='COP',minutos=minutos,horas=str(Decimal(minutos)/60),valor_hora=str(tarifa),franja=franja,
                minimo_minutos=r['minimo_emergencia'],criterio='Tarifa a la entrada para toda la emergencia',
                total=str((tarifa*Decimal(minutos)/60).quantize(Decimal('.01'),rounding=ROUND_HALF_UP)))
            resultado['pago_emergencia']=pago
        elif totales['EXTENDIDO']:
            pago=dict(estado='PENDIENTE_SALARIO',moneda='COP',divisor=r['divisor'],soporte=soporte,minutos=totales['EXTENDIDO'])
            if any(t['tipo']=='EXTENDIDO' and t['factor'] is None for t in tramos):
                pago['estado']='PENDIENTE_FACTOR';pago['mensaje']='Gerencia debe definir el factor de horario extendido para domingo o festivo.'
            elif salario is not None:
                salario=Decimal(str(salario))
                if not salario.is_finite() or salario<=0:raise ValueError('El sueldo debe ser positivo.')
                if not soporte.strip():raise ValueError('Falta la referencia del sueldo aplicable.')
                total=Decimal(0);detalles=[]
                for t in tramos:
                    if t['tipo']!='EXTENDIDO':continue
                    hora=salario/Decimal(r['divisor'])*Decimal(t['factor'])
                    subtotal=hora*Decimal(t['minutos'])/60;total+=subtotal
                    detalles.append(dict(**t,valor_hora=str(hora.quantize(Decimal('.000001'),rounding=ROUND_HALF_UP)),subtotal=str(subtotal.quantize(Decimal('.01'),rounding=ROUND_HALF_UP))))
                pago.update(estado='CALCULADO',salario_mensual=str(salario),horas=str(Decimal(totales['EXTENDIDO'])/60),
                    tramos=detalles,total=str(total.quantize(Decimal('.01'),rounding=ROUND_HALF_UP)))
            resultado['pago_extendido']=pago
        resultado['pago_liquidacion']=pago
    return resultado
