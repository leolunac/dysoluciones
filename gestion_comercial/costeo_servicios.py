"""Operaciones del costeo. Cada escritura bloquea primero la liquidación."""
from decimal import Decimal
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from operacion.models import ActividadTecnico, AccesorioActividad
from operacion.permisos_bitacora import es_usuario_externo
from .models import Liquidacion, DetalleLiquidacion, RevisionMaterialUtilizado
from .modelos_costeo import ConfiguracionCosteo, CosteoServicio, LineaCosteo, EventoCosteo
from .calculos_costeo import dinero, horas_por_tecnico, TARIFAS


def pertenece(usuario, *grupos):
    return bool(usuario.is_authenticated and usuario.is_active and not es_usuario_externo(usuario)
        and (usuario.is_superuser or usuario.groups.filter(name__in=grupos).exists()))


def consulta(usuario):
    return pertenece(usuario, 'GESTION_AUXILIAR', 'GESTION_FACTURACION', 'GESTION_COORDINADOR', 'GESTION_GERENCIA')


def elabora(usuario):
    return pertenece(usuario, 'GESTION_AUXILIAR', 'GESTION_FACTURACION')


def edita(usuario, liq):
    return elabora(usuario) and (usuario.is_superuser or liq.creado_por_id == usuario.pk) and liq.estado in ('BORRADOR', 'DEVUELTA')


def informes_validos():
    return ActividadTecnico.objects.filter(jornada_lavado__isnull=True,enviado_en__isnull=False, archivada_prueba_en__isnull=True).filter(
        Q(servicio__isnull=True) | Q(servicio__es_prueba=False))


def informes_origen(informe):
    qs = informes_validos().filter(cliente_id=informe.cliente_id)
    return qs.filter(servicio_id=informe.servicio_id) if informe.servicio_id else qs.filter(pk=informe.pk)


def snapshot(informes):
    resultado = []
    for i in informes:
        resultado.append(dict(id=i.pk, numero=i.numero_informe, tecnico=i.tecnico.nombre,
            tecnico_id=i.tecnico_id, cliente_id=i.cliente_id, servicio_id=i.servicio_id,
            fecha=i.fecha.isoformat(), llegada=i.hora_llegada.isoformat() if i.hora_llegada else None,
            salida=i.hora_salida.isoformat() if i.hora_salida else None,
            diagnostico=i.diagnostico, trabajo=i.labor_realizada,
            consumos=[dict(id=c.pk, accesorio=c.accesorio_id, descripcion=c.descripcion_otro,
                cantidad=str(c.cantidad), remision=c.detalle_remision_id)
                for c in i.accesorios_utilizados.order_by('pk')]))
    return resultado


def origen_vigente(costeo):
    actuales = list(informes_origen(costeo.informe_origen).select_related('tecnico').order_by('pk'))
    return snapshot(actuales) == costeo.origen_snapshot


def evento(costeo, usuario, accion, datos):
    EventoCosteo.objects.create(costeo=costeo, usuario=usuario, accion=accion, datos=datos)


def recalcular_costeo(liq):
    c = CosteoServicio.objects.get(liquidacion_id=liq.pk)
    totales = {k: Decimal(0) for k in ('MATERIAL', 'MANO_OBRA', 'HORA_ADICIONAL', 'TRANSPORTE', 'AUXILIO', 'OTRO')}
    costo = Decimal(0)
    costo_cobrable = Decimal(0)
    for linea in c.lineas.select_related('detalle'):
        costo += linea.costo
        if linea.cobrable:
            costo_cobrable += linea.costo
            totales[linea.detalle.tipo] += linea.subtotal_base_cobro
    cobrable = sum(totales.values(), Decimal(0))
    adm = dinero(cobrable*c.administracion/100)
    util = dinero(cobrable*c.utilidad/100)
    if c.modalidad == 'COTIZACION':
        base = dinero(c.cotizacion_snapshot['base'])
        adm = util = Decimal(0)
    else:
        base = cobrable + adm + util
    iva = dinero(base*c.iva/100)
    if max(costo, costo_cobrable, cobrable, base, base+iva) >= Decimal('1000000000000'):
        raise ValidationError('El importe excede el máximo permitido. Revise cantidades, tarifas y porcentajes.')
    valores = dict(subtotal_materiales=totales['MATERIAL'], mano_obra=totales['MANO_OBRA'],
        horas_adicionales=totales['HORA_ADICIONAL'], transporte=totales['TRANSPORTE'],
        otros_costos=totales['AUXILIO']+totales['OTRO'], valor_sin_iva=base,
        valor_iva=iva, valor_total=base+iva, fecha_actualizacion=timezone.now())
    Liquidacion.objects.filter(pk=liq.pk).update(**valores)
    for k,v in valores.items():
        setattr(liq, k, v)
    CosteoServicio.objects.filter(pk=c.pk).update(costo_total=costo, costo_cobrable=costo_cobrable,
        valor_administracion=adm, valor_utilidad=util)


def nueva_linea(c, *, clave, tipo, descripcion, cantidad, costo, real=None, origen=None, cobrable=True, confirmado=True, catalogo=None, base_cobro=None):
    base_unitaria = costo if base_cobro is None else base_cobro
    detalle = DetalleLiquidacion.objects.create(liquidacion=c.liquidacion, tipo=tipo,
        descripcion=descripcion[:250], cantidad=cantidad, valor_unitario=base_unitaria if cobrable else 0, catalogo=catalogo)
    linea = LineaCosteo.objects.create(costeo=c, detalle=detalle, clave=clave, cantidad=cantidad,
        cantidad_real=cantidad if real is None else real, costo_unitario=costo,
        base_cobro_unitario=base_unitaria, costo_confirmado=confirmado,
        origen=origen or {}, cobrable=cobrable)
    return linea


def _materiales(informes, costeo=None):
    consumos = list(AccesorioActividad.objects.filter(actividad__in=informes).select_for_update().order_by('pk'))
    revisiones = {r.consumo_id: r for r in RevisionMaterialUtilizado.objects.select_for_update(of=('self',)).filter(
        consumo__in=consumos).select_related('catalogo_precio', 'consumo__accesorio', 'cotizacion_incluida')}
    for consumo in consumos:
        r = revisiones.get(consumo.pk)
        if not r or r.estado == 'PENDIENTE':
            raise ValidationError('Hay materiales pendientes de clasificación comercial. Revise «Materiales utilizados» antes de preparar la liquidación.')
        if r.detalle_liquidacion_id and (not costeo or r.detalle_liquidacion.liquidacion_id != costeo.liquidacion_id):
            raise ValidationError('Un material de este servicio ya está incorporado en otra liquidación. Consulte la existente.')
        if r.cantidad_snapshot != consumo.cantidad:
            raise ValidationError('El consumo cambió después de su clasificación. Facturación debe revisarlo antes de liquidar.')
    return [revisiones[c.pk] for c in consumos]


def base_material(revision, producto, costo):
    """La base de venta conserva el precio aprobado en la revisión comercial."""
    precio = revision.valor_unitario_sugerido
    if revision.estado == 'FACTURAR':
        if precio is None or precio <= 0:
            raise ValidationError('El material a facturar no tiene un precio comercial válido guardado. Revise su clasificación antes de preparar la liquidación.')
        return precio
    # Materiales incluidos o no facturables conservan su referencia, sin cobrarla.
    if precio is not None:
        return precio
    return producto.precio_referencia if producto and producto.precio_referencia > 0 else costo


@transaction.atomic
def crear_costeo(informe_id, usuario, configuracion_id):
    if not elabora(usuario):
        raise PermissionDenied
    informe = informes_validos().select_related('servicio', 'cliente', 'tecnico').get(pk=informe_id)
    if informe.servicio_id:
        from operacion.models import Emergencia
        Emergencia.objects.select_for_update().get(pk=informe.servicio_id)
    else:
        informe = informes_validos().select_for_update(of=('self',)).get(pk=informe_id)
    existente = CosteoServicio.objects.filter(Q(servicio_id=informe.servicio_id) if informe.servicio_id else Q(informe_origen=informe)).first()
    if existente:
        return existente, False
    informes = list(informes_origen(informe).select_for_update(of=('self',)).select_related('tecnico').order_by('pk'))
    if Liquidacion.objects.exclude(estado='ANULADA').filter(informes_referencia__in=informes).exists():
        raise ValidationError('Ya existe una liquidación vinculada con estos informes. Consulte el listado antes de continuar.')
    conf = ConfiguracionCosteo.objects.get(pk=configuracion_id)
    if conf.vigente_desde > min(i.fecha for i in informes):
        raise ValidationError('La configuración elegida empieza después del servicio.')
    reglas = conf.reglas
    horas = horas_por_tecnico(informes, reglas)
    materiales = _materiales(informes)
    liq = Liquidacion.objects.create(cliente=informe.cliente, creado_por=usuario,
        descripcion='\n\n'.join(i.labor_realizada for i in informes if i.labor_realizada))
    c = CosteoServicio.objects.create(liquidacion=liq, informe_origen=informe, servicio=informe.servicio,
        configuracion=conf, reglas_snapshot=reglas, origen_snapshot=snapshot(informes),
        administracion=reglas['administracion'], utilidad=reglas['utilidad'], iva=reglas['iva'])
    liq.informes_referencia.set(informes)
    for r in materiales:
        producto = getattr(r.consumo.accesorio, 'producto_inventario', None) if r.consumo.accesorio_id else None
        costo = producto.costo_neto_ultimo if producto and producto.costo_neto_ultimo > 0 else Decimal(0)
        base_sugerida = base_material(r, producto, costo)
        origen = dict(tipo='material', consumo=r.consumo_id, clasificacion=r.estado,
            costo_sugerido=str(costo), base_sugerida=str(base_sugerida),
            cotizacion=r.cotizacion_numero_snapshot, codigo=r.codigo_snapshot,
            costo_fuente='Último costo neto de inventario' if costo else 'Costo pendiente de confirmar',
            precio_comercial=str(r.valor_unitario_sugerido) if r.valor_unitario_sugerido is not None else None)
        linea = nueva_linea(c, clave=f'material:{r.consumo_id}', tipo='MATERIAL', descripcion=r.descripcion_snapshot,
            cantidad=r.cantidad_snapshot, costo=costo, origen=origen, cobrable=r.estado=='FACTURAR',
            confirmado=bool(costo), catalogo=r.catalogo_precio, base_cobro=base_sugerida)
        r.detalle_liquidacion = linea.detalle
        r.save(update_fields=['detalle_liquidacion', 'actualizado'])
    nombres = {i.tecnico_id: i.tecnico.nombre for i in informes}
    for h in horas:
        nueva_linea(c, clave=f'hora:{h["tecnico"]}:{h["tarifa"]}',
            tipo='MANO_OBRA' if h['tarifa']=='normal' else 'HORA_ADICIONAL',
            descripcion=f'{nombres[h["tecnico"]]} · {TARIFAS[h["tarifa"]][0]}',
            cantidad=h['cantidad'], real=h['real'], costo=h['valor'],
            origen=dict(tipo='tiempo', tecnico=h['tecnico'], tarifa=h['tarifa'],
                costo_sugerido=str(h['valor']), base_sugerida=str(h['valor'])))
    liq.recalcular_totales()
    evento(c, usuario, 'Preparación desde informe técnico', dict(origen=c.origen_snapshot, reglas=reglas))
    return c, True


def bloquear(liquidacion_id, usuario, version, editar=False):
    liq = Liquidacion.objects.select_for_update().get(pk=liquidacion_id)
    c = CosteoServicio.objects.select_for_update().select_related('informe_origen').get(liquidacion=liq)
    if not consulta(usuario) or (editar and not edita(usuario, liq)):
        raise PermissionDenied
    if str(c.version) != str(version):
        raise ValidationError('La liquidación cambió en otra sesión. Actualice la página antes de guardar; sus cambios no se sobrescribieron.')
    return liq, c


def avanzar_version(c):
    c.version += 1
    c.save()


def valores_linea(linea):
    return dict(id=linea.pk, descripcion=linea.detalle.descripcion, cantidad=str(linea.cantidad),
        costo_unitario=str(linea.costo_unitario), base_cobro_unitario=str(linea.base_unitaria_efectiva),
        costo_interno=str(linea.costo), subtotal_base=str(linea.subtotal_base_cobro), confirmado=linea.costo_confirmado,
        cobrable=linea.cobrable, observaciones=linea.observaciones)


@transaction.atomic
def guardar_costeo(liquidacion_id, usuario, version, form, formularios):
    liq, c = bloquear(liquidacion_id, usuario, version, editar=True)
    lineas = list(c.lineas.select_related('detalle').order_by('pk'))
    enviados = [f.cleaned_data['linea_id'] for f in formularios]
    if enviados != [l.pk for l in lineas]:
        raise ValidationError('Los renglones cambiaron. Actualice la página antes de guardar.')
    anterior = dict(lineas=[valores_linea(l) for l in lineas], administracion=str(c.administracion),
        utilidad=str(c.utilidad), iva=str(c.iva), modalidad=c.modalidad,
        cotizacion=c.cotizacion_snapshot, alcance=c.observaciones_alcance, revisado=c.alcance_revisado)
    for linea, f in zip(lineas, formularios):
        d = f.cleaned_data
        if linea.origen.get('tipo') == 'material' and d['cantidad'] != linea.cantidad:
            raise ValidationError('La cantidad de un material debe coincidir con el consumo del informe.')
        if linea.origen.get('tipo') == 'material' and d['cobrable'] != linea.cobrable:
            raise ValidationError('La clasificación comercial de un material se conserva. No se puede cobrar nuevamente un material incluido.')
        if d['cantidad'] != linea.cantidad and not d['observaciones']:
            raise ValidationError('Explique el motivo al ajustar el tiempo o la cantidad a cobrar.')
        if (d['costo_unitario'] != linea.costo_unitario or d['base_cobro_unitario'] != linea.base_unitaria_efectiva) and not d['observaciones'].strip():
            raise ValidationError('Explique el ajuste del costo real o de la base de cobro.')
        linea.cantidad, linea.costo_unitario = d['cantidad'], d['costo_unitario']
        linea.base_cobro_unitario = d['base_cobro_unitario']
        linea.cobrable, linea.costo_confirmado, linea.observaciones = d['cobrable'], d['costo_confirmado'], d['observaciones']
        linea.save()
        DetalleLiquidacion.objects.filter(pk=linea.detalle_id).update(cantidad=linea.cantidad,
            valor_unitario=linea.base_unitaria_efectiva if linea.cobrable else 0,
            subtotal=linea.subtotal_base_cobro if linea.cobrable else 0, observaciones=linea.observaciones)
    d = form.cleaned_data
    cotizacion = d['cotizacion']
    if cotizacion:
        from .materiales_facturacion import _cotizaciones_aprobadas
        cotizacion = _cotizaciones_aprobadas().select_for_update().filter(pk=cotizacion.pk).first()
        if not cotizacion:
            raise ValidationError('La cotización cambió de estado. Actualice y vuelva a revisar.')
    if cotizacion and cotizacion.cliente_id != liq.cliente_id:
        raise ValidationError('La cotización debe pertenecer a esta unidad.')
    if d['modalidad'] == 'COTIZACION' and not cotizacion:
        raise ValidationError('Seleccione la cotización que cubre el valor global del servicio.')
    if cotizacion and d['modalidad'] == 'COSTOS' and not d['observaciones_alcance'].strip():
        raise ValidationError('Explique qué conceptos se cobrarán por fuera de la cotización, para evitar duplicar el cobro.')
    c.modalidad = d['modalidad']
    c.cotizacion = cotizacion
    c.cotizacion_snapshot = dict(id=cotizacion.pk, numero=cotizacion.numero_cotizacion,
        base=str(cotizacion.valor_sin_iva), iva=str(cotizacion.porcentaje_iva)) if cotizacion else {}
    c.administracion, c.utilidad = d['administracion'], d['utilidad']
    c.iva = cotizacion.porcentaje_iva if c.modalidad == 'COTIZACION' else d['iva']
    c.alcance_revisado, c.observaciones_alcance = d['alcance_revisado'], d['observaciones_alcance']
    avanzar_version(c)
    liq.recalcular_totales()
    evento(c, usuario, 'Ajuste del costeo', dict(anterior=anterior,
        nuevo=dict(lineas=[valores_linea(l) for l in lineas], administracion=str(c.administracion),
            utilidad=str(c.utilidad), iva=str(c.iva), modalidad=c.modalidad, cotizacion=c.cotizacion_snapshot,
            alcance=c.observaciones_alcance, revisado=c.alcance_revisado)))
    return c


@transaction.atomic
def agregar_concepto(liquidacion_id, usuario, version, datos):
    liq, c = bloquear(liquidacion_id, usuario, version, editar=True)
    tarifa = datos.get('tarifa')
    valor = Decimal(c.reglas_snapshot['tarifas'][tarifa]) if tarifa else datos['costo_unitario']
    tipo = 'AUXILIO' if tarifa and tarifa.startswith('aux_') else ('TRANSPORTE' if tarifa in ('vehiculo','carro','moto','fuera') else datos['tipo'])
    if tarifa in ('bomba', 'tablero'):
        tipo = 'MANO_OBRA'
    if tipo == 'MATERIAL':
        raise ValidationError('Los materiales se incorporan desde el consumo informado por el técnico.')
    import uuid
    linea = nueva_linea(c, clave=f'manual:{uuid.uuid4()}', tipo=tipo, descripcion=datos['descripcion'],
        cantidad=datos['cantidad'], costo=valor, base_cobro=datos.get('base_cobro_unitario'),
        cobrable=datos['cobrable'], origen=dict(tipo='manual', tarifa=tarifa))
    linea.observaciones = datos['observaciones']; linea.save(update_fields=['observaciones'])
    c.alcance_revisado = False
    avanzar_version(c); liq.recalcular_totales()
    evento(c, usuario, 'Concepto adicional', valores_linea(linea))


def validar_para_revision(c):
    if not origen_vigente(c):
        raise ValidationError('El informe o los consumos de origen cambiaron o hay nuevos informes. No se enviará una liquidación desactualizada; solicite revisar el origen.')
    if not c.alcance_revisado:
        raise ValidationError('Confirme la revisión de cotización, contrato y alcance de lo que se cobrará.')
    if c.lineas.filter(costo_confirmado=False).exists():
        raise ValidationError('Confirme el costo de todos los renglones, incluso los incluidos sin cobro separado.')
    if c.modalidad == 'COTIZACION':
        from .materiales_facturacion import _cotizaciones_aprobadas
        if not _cotizaciones_aprobadas().filter(pk=c.cotizacion_id, cliente_id=c.liquidacion.cliente_id).exists():
            raise ValidationError('La cotización vinculada ya no está disponible para facturar.')
        actual = c.cotizacion
        if str(actual.valor_sin_iva) != c.cotizacion_snapshot.get('base') or str(actual.porcentaje_iva) != c.cotizacion_snapshot.get('iva'):
            raise ValidationError('La cotización cambió. Guarde nuevamente el costeo para revisar su valor vigente.')


@transaction.atomic
def cambiar_estado(liquidacion_id, usuario, version, accion, observacion='', factura=''):
    liq, c = bloquear(liquidacion_id, usuario, version)
    antes = liq.estado
    if accion == 'enviar' and edita(usuario, liq):
        validar_para_revision(c); liq.estado = 'REVISION'
    elif accion in ('aprobar', 'devolver') and pertenece(usuario, 'GESTION_COORDINADOR') and (usuario.is_superuser or usuario.pk != liq.creado_por_id) and antes == 'REVISION':
        if accion == 'aprobar':
            validar_para_revision(c)
            if not liq.trabajo_revisado:
                raise ValidationError('Guarde el concepto revisado de coordinación antes de aprobar.')
            liq.estado = 'APROBADA'
        else:
            if not observacion.strip():
                raise ValidationError('Indique el motivo de la devolución.')
            liq.estado = 'DEVUELTA'; liq.observaciones_revision = observacion.strip()
        liq.revisado_por = usuario; liq.fecha_revision = timezone.now()
    elif accion == 'facturacion' and pertenece(usuario, 'GESTION_COORDINADOR') and antes == 'APROBADA':
        validar_para_revision(c); liq.estado = 'LISTA_FACTURAR'
    elif accion == 'facturada' and pertenece(usuario, 'GESTION_FACTURACION') and antes == 'LISTA_FACTURAR':
        validar_para_revision(c)
        if not factura.strip() or len(factura.strip()) > 50:
            raise ValidationError('Indique un número de factura válido (máximo 50 caracteres).')
        liq.estado = 'FACTURADA'; liq.numero_factura = factura.strip(); liq.fecha_facturacion = timezone.now()
    else:
        raise PermissionDenied('No puede realizar esta acción en el estado actual.')
    liq.save(); avanzar_version(c)
    evento(c, usuario, f'Estado: {antes} → {liq.estado}', dict(observacion=observacion, factura=factura))
    return c


@transaction.atomic
def actualizar_origen(liquidacion_id, usuario, version):
    """Incorpora informes nuevos; conserva el historial de la preparación anterior."""
    liq,c=bloquear(liquidacion_id,usuario,version,editar=True)
    informes=list(informes_origen(c.informe_origen).select_for_update(of=('self',)).select_related('tecnico').order_by('pk'))
    if not informes: raise ValidationError('Ya no hay informes válidos para este servicio.')
    if Liquidacion.objects.exclude(pk=liq.pk).exclude(estado='ANULADA').filter(informes_referencia__in=informes).exists():
        raise ValidationError('Un informe ya está vinculado con otra liquidación.')
    materiales=_materiales(informes,c)
    claves={f'material:{r.consumo_id}' for r in materiales}
    if c.lineas.filter(origen__tipo='material').exclude(clave__in=claves).exists():
        raise ValidationError('Falta un consumo previamente vinculado. Revise la corrección del informe antes de actualizar.')
    antes=dict(origen=c.origen_snapshot,lineas=[valores_linea(l) for l in c.lineas.select_related('detalle')],
        diagnostico=liq.diagnostico_revisado,trabajo=liq.trabajo_revisado)
    horas=horas_por_tecnico(informes,c.reglas_snapshot)
    for r in materiales:
        if c.lineas.filter(clave=f'material:{r.consumo_id}').exists(): continue
        producto=getattr(r.consumo.accesorio,'producto_inventario',None) if r.consumo.accesorio_id else None
        costo=producto.costo_neto_ultimo if producto and producto.costo_neto_ultimo>0 else Decimal(0)
        base_sugerida=base_material(r, producto, costo)
        linea=nueva_linea(c,clave=f'material:{r.consumo_id}',tipo='MATERIAL',descripcion=r.descripcion_snapshot,
            cantidad=r.cantidad_snapshot,costo=costo,base_cobro=base_sugerida,cobrable=r.estado=='FACTURAR',confirmado=bool(costo),
            catalogo=r.catalogo_precio,origen=dict(tipo='material',consumo=r.consumo_id,clasificacion=r.estado,
                costo_sugerido=str(costo),base_sugerida=str(base_sugerida),
                cotizacion=r.cotizacion_numero_snapshot,codigo=r.codigo_snapshot,
                costo_fuente='Último costo neto de inventario' if costo else 'Costo pendiente de confirmar'))
        r.detalle_liquidacion=linea.detalle;r.save(update_fields=['detalle_liquidacion','actualizado'])
    # Se reconstruyen solo los tiempos automáticos. Los adicionales manuales se conservan.
    tiempo=list(c.lineas.filter(origen__tipo='tiempo'))
    ids=[l.detalle_id for l in tiempo]
    c.lineas.filter(pk__in=[l.pk for l in tiempo]).delete()
    DetalleLiquidacion.objects.filter(pk__in=ids).delete()
    nombres={i.tecnico_id:i.tecnico.nombre for i in informes}
    for h in horas:
        nueva_linea(c,clave=f'hora:{h["tecnico"]}:{h["tarifa"]}',tipo='MANO_OBRA' if h['tarifa']=='normal' else 'HORA_ADICIONAL',
            descripcion=f'{nombres[h["tecnico"]]} · {TARIFAS[h["tarifa"]][0]}',cantidad=h['cantidad'],real=h['real'],costo=h['valor'],
            origen=dict(tipo='tiempo',tecnico=h['tecnico'],tarifa=h['tarifa'],
                costo_sugerido=str(h['valor']),base_sugerida=str(h['valor'])))
    c.origen_snapshot=snapshot(informes);c.alcance_revisado=False
    liq.descripcion='\n\n'.join(i.labor_realizada for i in informes if i.labor_realizada)
    liq.diagnostico_revisado='';liq.trabajo_revisado='';liq.concepto_revisado_por=None;liq.concepto_revisado_en=None
    liq.save();liq.informes_referencia.set(informes)
    avanzar_version(c);liq.recalcular_totales()
    evento(c,usuario,'Actualización desde informes; recalcular tiempos y revisar concepto',dict(anterior=antes,nuevo=c.origen_snapshot))
