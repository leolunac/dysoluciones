import hashlib
import json
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from gestion_humana.models import Empleado
from .models import BienInventariable, ActaBien, MovimientoBien
from .bienes_permisos import exigir_bienes

CAMPOS = ("categoria", "nombre", "marca", "modelo", "serial", "fecha_adquisicion",
          "valor_adquisicion", "referencia_factura", "factura", "ubicacion", "observaciones")


def _valor(valor):
    if hasattr(valor, "chunks") and not getattr(valor, "_committed", False):
        h=hashlib.sha256();pos=valor.tell()
        for bloque in valor.chunks():h.update(bloque)
        valor.seek(pos)
        return {"archivo":valor.name,"sha256":h.hexdigest()}
    if hasattr(valor,"name"): return valor.name
    return str(valor) if valor is not None else None


def foto_bien(bien):
    datos={c:_valor(getattr(bien,c)) for c in CAMPOS}
    datos.update(codigo=bien.codigo,estado=bien.estado,
        responsable_id=bien.responsable_id,
        responsable_nombre=bien.responsable.nombre_completo if bien.responsable_id else "")
    return datos


def _acta(usuario, tipo, solicitud, datos, observaciones="", empleado=None):
    exigir_bienes(usuario, escritura=True)
    get_user_model().objects.select_for_update().get(pk=usuario.pk)
    huella=hashlib.sha256(json.dumps(datos,sort_keys=True,default=str,ensure_ascii=False).encode()).hexdigest()
    existente=ActaBien.objects.filter(solicitud=solicitud).first()
    if existente:
        if existente.registrado_por_id!=usuario.pk or existente.tipo!=tipo or existente.huella!=huella:
            raise ValidationError("Esta solicitud ya fue usada con otros datos. Abra un formulario nuevo.")
        return existente,False
    return ActaBien.objects.create(tipo=tipo,solicitud=solicitud,huella=huella,
        registrado_por=usuario,observaciones=observaciones,empleado=empleado,
        empleado_nombre=empleado.nombre_completo if empleado else ""),True


def guardar_bien(usuario, datos, solicitud, bien_id=None, motivo="Registro inicial"):
    bien=None;archivo_anterior=None
    try:
        with transaction.atomic():
            exigir_bienes(usuario, escritura=True)
            payload={c:_valor(datos.get(c)) for c in CAMPOS}
            payload.update(bien_id=bien_id,motivo=motivo)
            acta,nueva=_acta(usuario,"ACTUALIZACION" if bien_id else "ALTA",solicitud,payload,motivo)
            if not nueva:return acta
            if bien_id:
                bien=BienInventariable.objects.select_for_update().get(pk=bien_id)
                if bien.estado=="BAJA":raise ValidationError("Los bienes dados de baja conservan sus datos históricos.")
                anterior=foto_bien(bien);archivo_anterior=bien.factura.name
                if not motivo.strip():raise ValidationError("Indique el motivo de la actualización.")
            else:
                bien=BienInventariable(creado_por=usuario);anterior={}
            for campo in CAMPOS:
                if campo in datos:
                    valor=datos[campo]
                    if campo=="factura" and valor is None:continue
                    setattr(bien,campo, None if campo=="factura" and valor is False else valor)
            bien.actualizado_por=usuario
            bien.full_clean();bien.save()
            MovimientoBien.objects.create(acta=acta,bien=bien,anterior=anterior,nuevo=foto_bien(bien))
            return acta
    except Exception:
        if bien and bien.factura and bien.factura.name!=archivo_anterior and bien.factura._committed:
            nombre=bien.factura.name
            if nombre.startswith("bienes/") and not BienInventariable.objects.filter(factura=nombre).exists():
                bien.factura.storage.delete(nombre)
        raise


@transaction.atomic
def mover_bienes(usuario,tipo,ids,solicitud,empleado_id=None,ubicacion="Bodega",observaciones="",estado=None,confirmado=False):
    exigir_bienes(usuario,escritura=True)
    ids=sorted(set(int(pk) for pk in ids))
    if not ids:raise ValidationError("Seleccione al menos un bien.")
    if tipo not in {"ENTREGA","DEVOLUCION","ESTADO"}:raise ValidationError("Operación inválida.")
    payload=dict(ids=ids,empleado=empleado_id,ubicacion=ubicacion,observaciones=observaciones,estado=estado,confirmado=confirmado)
    acta,nueva=_acta(usuario,tipo,solicitud,payload,observaciones)
    if not nueva:return acta
    empleado=None
    if tipo in {"ENTREGA","DEVOLUCION"}:
        empleado=Empleado.objects.select_for_update().filter(pk=empleado_id).first()
        if not empleado:raise ValidationError("Seleccione el trabajador correspondiente.")
        if tipo=="ENTREGA" and empleado.estado!="ACTIVO":raise ValidationError("Solo puede entregar bienes a trabajadores activos.")
        acta.empleado=empleado;acta.empleado_nombre=empleado.nombre_completo
        acta.save(update_fields=["empleado","empleado_nombre"])
    bienes=list(BienInventariable.objects.select_for_update().filter(pk__in=ids).order_by("pk"))
    if len(bienes)!=len(ids):raise ValidationError("Algún bien ya no existe.")
    if tipo=="DEVOLUCION" and not confirmado:raise ValidationError("Confirme la recepción física de los bienes.")
    if tipo=="ESTADO" and (estado not in {"DISPONIBLE","REPARACION","BAJA"} or not observaciones.strip()):
        raise ValidationError("Indique el nuevo estado y el motivo.")
    if tipo!="ENTREGA" and not ubicacion.strip():raise ValidationError("Indique la ubicación de destino.")
    for bien in bienes:
        anterior=foto_bien(bien)
        if tipo=="ENTREGA":
            if bien.estado!="DISPONIBLE" or bien.responsable_id:raise ValidationError(f"{bien.codigo} ya no está disponible.")
            bien.estado="ASIGNADO";bien.responsable=empleado;bien.ubicacion="En poder del responsable"
        elif tipo=="DEVOLUCION":
            if bien.estado!="ASIGNADO" or bien.responsable_id!=empleado.pk:
                raise ValidationError(f"{bien.codigo} no está asignado al trabajador seleccionado.")
            bien.estado="DISPONIBLE";bien.responsable=None;bien.ubicacion=ubicacion
        else:
            if bien.responsable_id:raise ValidationError(f"Registre primero la devolución de {bien.codigo}.")
            if bien.estado=="BAJA":raise ValidationError("Un bien dado de baja conserva su historial y no puede reactivarse aquí.")
            bien.estado=estado;bien.ubicacion=ubicacion
        bien.actualizado_por=usuario;bien.full_clean();bien.save()
        MovimientoBien.objects.create(acta=acta,bien=bien,anterior=anterior,nuevo=foto_bien(bien))
    return acta
