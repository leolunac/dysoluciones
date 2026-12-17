"""Una liquidación manual por informe aprobado, con revisión comercial."""
from decimal import Decimal,ROUND_HALF_UP
from django.core.exceptions import PermissionDenied,ValidationError
from django.db import transaction
from django.utils import timezone
from operacion.models import InformeLavado,LavadoTanque
from operacion.informes_lavado import interno,gestor,registrar
from .models import Liquidacion,DetalleLiquidacion
from .modelos_costeo import CosteoServicio


def pertenece(user,*grupos):
    return interno(user) and (user.is_superuser or user.groups.filter(name__in=grupos).exists())


def consulta_lavados(user):
    return pertenece(user,'GESTION_FACTURACION','GESTION_AUXILIAR','GESTION_COORDINADOR','GESTION_SUPERVISOR','GESTION_GERENCIA')


def prepara(user):return pertenece(user,'GESTION_FACTURACION','GESTION_AUXILIAR')


def edita(user,liq):return prepara(user) and (user.is_superuser or liq.creado_por_id==user.pk)


def totales(liq,informe):
    base=sum((d.subtotal for d in liq.detalles.all()),Decimal('0'))
    iva=(base*informe.iva_liquidacion/Decimal('100')).quantize(Decimal('.01'),rounding=ROUND_HALF_UP)
    total=base+iva
    if total>Decimal('999999999999.99'):raise ValidationError('El importe supera el máximo permitido.')
    liq.subtotal_materiales=0;liq.mano_obra=0;liq.horas_adicionales=0;liq.transporte=0;liq.otros_costos=base
    liq.valor_sin_iva=base;liq.valor_iva=iva;liq.valor_total=total
    liq.save(update_fields=['subtotal_materiales','mano_obra','horas_adicionales','transporte','otros_costos','valor_sin_iva','valor_iva','valor_total','fecha_actualizacion'])


@transaction.atomic
def guardar_liquidacion(informe_id,user,version,accion,datos):
    pk=InformeLavado.objects.values_list('programacion_id',flat=True).get(pk=informe_id)
    p=LavadoTanque.objects.select_for_update().get(pk=pk)
    informe=InformeLavado.objects.select_for_update().get(pk=informe_id)
    if not consulta_lavados(user):raise PermissionDenied('No tiene acceso comercial a los lavados.')
    if not p.servicio_id or p.servicio.es_prueba:raise ValidationError('El lavado debe estar asociado a un servicio real aprobado.')
    if informe.estado!='APROBADO' or not p.aprobado or not p.ejecutado:raise ValidationError('El informe debe estar aprobado antes de liquidarse.')
    if accion=='crear' and not prepara(user):raise PermissionDenied('Solo Facturación o Auxiliar puede preparar la liquidación.')
    if accion=='crear' and informe.liquidacion_id:return informe
    if str(version)!=str(informe.version_liquidacion):raise ValidationError('La liquidación cambió. Recargue la página antes de continuar.')
    liq=Liquidacion.objects.select_for_update().get(pk=informe.liquidacion_id) if informe.liquidacion_id else None
    if liq and liq.es_prueba:raise ValidationError('Una liquidación marcada como prueba no puede facturarse desde este flujo.')
    if accion in ['crear','guardar']:
        if not prepara(user) or (liq and not edita(user,liq)):raise PermissionDenied('Solo el autor de Facturación o Auxiliar puede editar el valor.')
        if liq and liq.estado not in ['BORRADOR','DEVUELTA']:raise ValidationError('El valor ya está en revisión o aprobado.')
        try:
            base=Decimal(datos['valor']);iva=Decimal(datos['iva'])
            if not base.is_finite() or not iva.is_finite() or base<=0 or iva<0 or iva>100:
                raise ValueError
            if base.as_tuple().exponent < -2 or iva.as_tuple().exponent < -2:raise ValueError
        except (KeyError,ValueError,ArithmeticError):raise ValidationError('Indique un valor positivo y un IVA entre 0 y 100, con máximo dos decimales.')
        if base*(1+iva/100)>Decimal('999999999999.99'):raise ValidationError('El importe supera el máximo permitido.')
        concepto=str(datos.get('concepto','')).strip()
        if not concepto or len(concepto)>250:raise ValidationError('Indique el concepto de cobro, máximo 250 caracteres.')
        if not liq:
            if p.servicio_id and CosteoServicio.objects.filter(servicio_id=p.servicio_id).exists():
                raise ValidationError('Este servicio ya tiene un costeo. Revíselo para evitar duplicar la liquidación.')
            liq=Liquidacion.objects.create(cliente=p.cliente,descripcion=concepto,creado_por=user,estado='BORRADOR')
            informe.liquidacion=liq;informe.iva_liquidacion=iva;informe.save(update_fields=['liquidacion','iva_liquidacion'])
            liq.informes_referencia.set(informe.jornadas.exclude(actividad=None).values_list('actividad_id',flat=True))
        else:
            informe.iva_liquidacion=iva;informe.save(update_fields=['iva_liquidacion'])
            liq.descripcion=concepto;liq.save(update_fields=['descripcion','fecha_actualizacion'])
        detalle=liq.detalles.first()
        if detalle:
            detalle.descripcion=concepto;detalle.cantidad=1;detalle.valor_unitario=base;detalle.save()
        else:DetalleLiquidacion.objects.create(liquidacion=liq,tipo='OTRO',descripcion=concepto,cantidad=1,valor_unitario=base)
        totales(liq,informe)
    else:
        if not liq:raise ValidationError('Primero prepare la liquidación con su valor.')
        if accion=='enviar':
            if not edita(user,liq):raise PermissionDenied('Solo el autor envía esta liquidación.')
            if liq.estado not in ['BORRADOR','DEVUELTA'] or liq.valor_total<=0:raise ValidationError('La liquidación no está lista para revisión.')
            liq.estado='REVISION'
        elif accion in ['aprobar','devolver']:
            if not gestor(user) or (not user.is_superuser and liq.creado_por_id==user.pk):raise PermissionDenied('La liquidación debe revisarla Coordinación o Supervisión, distinta de su autor.')
            if liq.estado!='REVISION':raise ValidationError('La liquidación no está pendiente de revisión.')
            if accion=='devolver':
                motivo=str(datos.get('motivo','')).strip()
                if not motivo:raise ValidationError('Escriba el motivo para devolver.')
                liq.estado='DEVUELTA';liq.observaciones_revision=motivo
            else:
                liq.estado='APROBADA';liq.revisado_por=user;liq.fecha_revision=timezone.now();liq.observaciones_revision=''
                liq.trabajo_revisado=liq.descripcion;liq.concepto_revisado_por=user;liq.concepto_revisado_en=timezone.now()
        elif accion=='facturacion':
            if not gestor(user):raise PermissionDenied('Solo Coordinación o Supervisión puede enviar a Facturación.')
            if liq.estado!='APROBADA':raise ValidationError('Primero debe aprobarse la liquidación.')
            liq.estado='LISTA_FACTURAR'
        elif accion=='facturada':
            if not pertenece(user,'GESTION_FACTURACION'):raise PermissionDenied('Solo Facturación puede registrar la factura.')
            if liq.estado!='LISTA_FACTURAR':raise ValidationError('La liquidación no está lista para facturar.')
            numero=str(datos.get('numero_factura','')).strip()
            if not numero or len(numero)>50:raise ValidationError('Registre el número de la factura emitida, máximo 50 caracteres.')
            liq.numero_factura=numero;liq.fecha_facturacion=timezone.now();liq.estado='FACTURADA'
        else:raise ValidationError('Acción inválida.')
        liq.save()
    informe.version_liquidacion+=1;informe.save(update_fields=['version_liquidacion'])
    registrar(p,user,'LIQUIDACION_'+accion.upper(),liquidacion=liq.pk,estado=liq.estado,base=str(liq.valor_sin_iva),iva=str(liq.valor_iva),total=str(liq.valor_total),iva_porcentaje=str(informe.iva_liquidacion),concepto=liq.descripcion,motivo=liq.observaciones_revision,numero_factura=liq.numero_factura)
    return informe
