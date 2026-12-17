"""Permisos y operaciones atómicas del informe de lavado."""
from io import BytesIO
from datetime import datetime
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.base import ContentFile
from django.db import transaction
from django.utils import timezone
from PIL import Image, ImageOps, UnidentifiedImageError
from .models import (LavadoTanque, Tecnico, InformeLavado, TanqueInformeLavado,
                     FotoInformeLavado, JornadaLavado, EventoLavado, ActividadTecnico)
from .permisos_bitacora import es_usuario_externo
from .firmas_lavados import capturar_firma


def interno(user):
    return user.is_authenticated and user.is_active and not es_usuario_externo(user)


def gestor(user):
    return interno(user) and (user.is_superuser or user.groups.filter(name__in=['GESTION_COORDINADOR','GESTION_SUPERVISOR']).exists())


def consulta(user):
    return gestor(user) or (interno(user) and user.groups.filter(name='GESTION_GERENCIA').exists())


def tecnico_usuario(user):
    if not interno(user): return None
    return Tecnico.objects.filter(user=user,activo=True).first()


def autoriza(user, programacion):
    tecnico = tecnico_usuario(user)
    return consulta(user) or bool(tecnico and programacion.tecnicos_asignados.filter(pk=tecnico.pk).exists())


def responsable(user, programacion):
    tecnico=tecnico_usuario(user)
    return bool(tecnico and programacion.servicio_id
        and programacion.servicio.tecnico_id==tecnico.pk
        and programacion.tecnicos_asignados.filter(pk=tecnico.pk).exists())


def puede_preparar(user, programacion):
    return gestor(user) or responsable(user, programacion)


def registrar(programacion, user, accion, **datos):
    EventoLavado.objects.create(programacion=programacion,usuario=user,accion=accion,datos=datos)


def editable(user, informe):
    if not autoriza(user,informe.programacion): raise PermissionDenied('No tiene asignado este lavado.')
    if not gestor(user) and informe.programacion.fecha_vigente > timezone.localdate():
        raise ValidationError('El formulario se habilita a partir de la fecha programada.')
    if not puede_preparar(user,informe.programacion):
        raise PermissionDenied('Solo el técnico responsable y Coordinación o Supervisión pueden completar y enviar el informe. Los compañeros tienen acceso de consulta.')
    if informe.estado not in ['BORRADOR','DEVUELTO']:
        raise ValidationError('El informe está en revisión o aprobado y solo admite consulta.')
    if not informe.programacion.servicio_id:
        raise ValidationError('Primero debe asignarse el equipo de trabajo a esta programación.')


def validar_version(informe, valor):
    if str(informe.version) != str(valor):
        raise ValidationError('Otra persona actualizó el informe. Recargue la página antes de continuar.')


def tipo_agua_validado(valor):
    if valor and valor not in dict(TanqueInformeLavado.TIPOS_AGUA):
        raise ValidationError('Tipo de agua inválido. Seleccione agua tratada, agua lluvia o agua potable.')
    return valor


def imagen_segura(archivo):
    if not archivo or archivo.size > 12 * 1024 * 1024:
        raise ValidationError('Seleccione una imagen de hasta 12 MB.')
    try:
        img=Image.open(archivo)
        if img.format not in ['JPEG','PNG','WEBP'] or img.width*img.height>30000000:
            raise ValidationError('Use una fotografía JPG, PNG o WEBP de hasta 30 megapíxeles.')
        img.load();img=ImageOps.exif_transpose(img).convert('RGB');img.thumbnail((1800,1800))
        salida=BytesIO();img.save(salida,format='JPEG',quality=85,optimize=True)
        return ContentFile(salida.getvalue(),name='foto.jpg')
    except (UnidentifiedImageError,OSError,ValueError,Image.DecompressionBombError) as exc:
        raise ValidationError('No se pudo leer la fotografía. Use JPG, PNG o WEBP.') from exc


@transaction.atomic
def operar(informe_id,user,version,accion,datos,archivos=None):
    programacion_id=InformeLavado.objects.values_list('programacion_id',flat=True).get(pk=informe_id)
    p=LavadoTanque.objects.select_for_update().get(pk=programacion_id)
    informe=InformeLavado.objects.select_for_update().get(pk=informe_id)
    informe.programacion=p
    if not autoriza(user,p): raise PermissionDenied('No tiene acceso a este lavado.')
    validar_version(informe,version)
    if accion=='completar_tipo_agua':
        if not gestor(user):raise PermissionDenied('Solo Coordinación o Supervisión puede revisar esta actualización.')
        if informe.estado!='APROBADO':raise ValidationError('Complete el tipo de agua en los datos del tanque antes de enviar.')
        tanque=informe.tanques.filter(pk=datos.get('tanque_id') if str(datos.get('tanque_id','')).isdigit() else 0).first()
        tipo=datos.get('tipo_agua','')
        if not tanque or tanque.tipo_agua or tipo not in dict(TanqueInformeLavado.TIPOS_AGUA):
            raise ValidationError('Seleccione un tipo válido para un tanque que aún no lo tenga registrado.')
        if datos.get('confirmar_revision')!='on':raise ValidationError('Confirme la revisión de esta actualización.')
        anterior=informe.pdf.name
        aprobacion_anterior={'usuario':informe.aprobado_por_id,'fecha':str(informe.aprobado_en)}
        tanque.tipo_agua=tipo;tanque.save(update_fields=['tipo_agua'])
        informe.aprobado_por=user;informe.aprobado_en=timezone.now()
        capturar_firma(informe,user)
        from .pdf_informe_lavado import construir_pdf
        try:pdf=construir_pdf(informe)
        except OSError as exc:raise ValidationError('No se pudo leer una fotografía del informe.') from exc
        informe.pdf.save('informe.pdf',ContentFile(pdf),save=False)
        informe.version+=1;informe.save(update_fields=['pdf','version','actualizado_en','aprobado_por','aprobado_en','firma_nombre','firma_cargo','firma_imagen'])
        registrar(p,user,'COMPLETAR_TIPO_AGUA',tanque=tanque.pk,tipo_agua=tipo,aprobacion_anterior=aprobacion_anterior,archivo_anterior=anterior,archivo_nuevo=informe.pdf.name)
        return informe
    if accion=='firmar_aprobado':
        if not gestor(user) or informe.aprobado_por_id!=user.pk:
            raise PermissionDenied('Solo el revisor que aprobó este informe puede incorporar su firma.')
        if informe.estado!='APROBADO' or datos.get('confirmar_firma')!='on':
            raise ValidationError('Confirme que revisó el informe y autoriza incorporar su firma.')
        capturar_firma(informe,user)
        from .pdf_informe_lavado import construir_pdf
        anterior=informe.pdf.name
        try:pdf=construir_pdf(informe)
        except OSError as exc:raise ValidationError('No se pudo leer una fotografía o la firma del informe.') from exc
        informe.pdf.save('informe.pdf',ContentFile(pdf),save=False)
        informe.version+=1;informe.save()
        registrar(p,user,'INCORPORAR_FIRMA',archivo_anterior=anterior,archivo_nuevo=informe.pdf.name)
        return informe
    if accion=='actualizar_pdf':
        if not gestor(user):raise PermissionDenied('Solo Coordinación o Supervisión pueden actualizar la presentación del PDF.')
        if informe.estado!='APROBADO':raise ValidationError('Primero debe aprobarse el informe.')
        from .pdf_informe_lavado import construir_pdf
        try:pdf=construir_pdf(informe)
        except OSError as exc:raise ValidationError('No se pudo leer una fotografía. Revise los archivos del informe.') from exc
        anterior=informe.pdf.name
        informe.pdf.save('informe.pdf',ContentFile(pdf),save=False)
        registrar(p,user,'ACTUALIZAR_PDF',archivo_anterior=anterior,archivo_nuevo=informe.pdf.name)
        informe.version+=1
        informe.save(update_fields=['pdf','version','actualizado_en'])
        return informe
    if accion in ['aprobar','devolver']:
        if not gestor(user): raise PermissionDenied('Solo Coordinación o Supervisión revisan el informe.')
        if informe.estado!='REVISION': raise ValidationError('El informe no está pendiente de revisión.')
        if accion=='devolver':
            motivo=datos.get('motivo','').strip()
            if not motivo: raise ValidationError('Escriba el motivo para devolver.')
            informe.estado='DEVUELTO';informe.observacion_revision=motivo
            p.aprobado=False;p.publicado_cliente=False
            registrar(p,user,'DEVOLVER',motivo=motivo)
        else:
            from .pdf_informe_lavado import construir_pdf
            informe.aprobado_por=user;informe.aprobado_en=timezone.now()
            capturar_firma(informe,user)
            try:pdf=construir_pdf(informe)
            except OSError as exc:
                raise ValidationError('No se pudo leer una fotografía. Revise los archivos antes de aprobar.') from exc
            informe.pdf.save('informe.pdf',ContentFile(pdf),save=False)
            informe.estado='APROBADO';informe.aprobado_por=user;informe.aprobado_en=timezone.now()
            informe.observacion_revision='';p.aprobado=True
            # El archivo queda disponible para entrega; no se envía ni publica automáticamente.
            registrar(p,user,'APROBAR')
        p.save(update_fields=['aprobado','publicado_cliente','actualizado_en'])
    else:
        editable(user,informe)
        if accion=='guardar':
            for campo in ['contacto','ubicacion','procedimiento','observaciones']:
                valor=datos.get(campo,'').strip()
                limite=180 if campo=='contacto' else 250 if campo=='ubicacion' else 15000
                if len(valor)>limite: raise ValidationError('El texto supera el tamaño permitido.')
                setattr(informe,campo,valor)
        elif accion=='tanque':
            torre=datos.get('torre','').strip();tanque=datos.get('tanque','').strip()
            if not torre or not tanque or len(torre)>100 or len(tanque)>150:
                raise ValidationError('Indique torre o zona y nombre del tanque.')
            if informe.tanques.filter(torre=torre,tanque=tanque).exists():
                raise ValidationError('Este tanque ya está registrado en esa ubicación.')
            TanqueInformeLavado.objects.create(informe=informe,torre=torre,tanque=tanque,
                tipo_agua=tipo_agua_validado(datos.get('tipo_agua','')),capacidad=datos.get('capacidad','').strip()[:100],estado_inicial=datos.get('estado_inicial','').strip()[:5000],
                trabajo_realizado=datos.get('trabajo_realizado','').strip()[:5000],estado_final=datos.get('estado_final','').strip()[:5000],
                orden=informe.tanques.count()+1)
        elif accion=='editar_tanque':
            t=informe.tanques.filter(pk=datos.get('tanque_id') if str(datos.get('tanque_id','')).isdigit() else 0).first()
            if not t: raise ValidationError('Tanque inválido.')
            t.tipo_agua=tipo_agua_validado(datos.get('tipo_agua',''))
            for campo in ['capacidad','estado_inicial','trabajo_realizado','estado_final']:
                setattr(t,campo,datos.get(campo,'').strip()[:100 if campo=='capacidad' else 5000])
            t.save()
        elif accion=='foto':
            t=informe.tanques.filter(pk=datos.get('tanque_id') if str(datos.get('tanque_id','')).isdigit() else 0).first()
            etapa=datos.get('etapa')
            if not t or etapa not in dict(FotoInformeLavado.ETAPAS): raise ValidationError('Seleccione tanque y etapa válidos.')
            if t.fotos.filter(activa=True).count()>=60: raise ValidationError('El tanque ya tiene 60 fotografías. Retire las que no correspondan.')
            foto=imagen_segura((archivos or {}).get('archivo'))
            FotoInformeLavado.objects.create(tanque=t,etapa=etapa,archivo=foto,
                descripcion=datos.get('descripcion','').strip()[:250],orden=t.fotos.filter(etapa=etapa).count()+1,cargada_por=user)
        elif accion=='actualizar_foto':
            foto=FotoInformeLavado.objects.filter(tanque__in=informe.tanques.all(),pk=datos.get('foto_id') if str(datos.get('foto_id','')).isdigit() else 0,activa=True).first()
            if not foto or datos.get('etapa') not in dict(FotoInformeLavado.ETAPAS):raise ValidationError('Foto o etapa inválida.')
            orden=str(datos.get('orden',''))
            if not orden.isdigit() or not 1<=int(orden)<=1000:raise ValidationError('Indique un orden entre 1 y 1000.')
            foto.orden=int(orden);foto.etapa=datos['etapa'];foto.descripcion=datos.get('descripcion','').strip()[:250]
            foto.save(update_fields=['orden','etapa','descripcion'])
        elif accion=='retirar_tanque':
            t=informe.tanques.filter(pk=datos.get('tanque_id') if str(datos.get('tanque_id','')).isdigit() else 0).first()
            if not t or t.fotos.exists():raise ValidationError('Solo se puede retirar un tanque sin fotografías registradas.')
            t.delete()
        elif accion=='retirar_foto':
            foto=FotoInformeLavado.objects.filter(tanque__in=informe.tanques.all(),pk=datos.get('foto_id') if str(datos.get('foto_id','')).isdigit() else 0).first()
            if not foto: raise ValidationError('Foto inválida.')
            foto.activa=False;foto.save(update_fields=['activa'])
        elif accion=='jornada':
            t=tecnico_usuario(user)
            if puede_preparar(user,p) and datos.get('tecnico'):t=p.tecnicos_asignados.filter(pk=datos.get('tecnico') if str(datos.get('tecnico','')).isdigit() else 0).first()
            if not t or not p.tecnicos_asignados.filter(pk=t.pk).exists(): raise ValidationError('Técnico no asignado.')
            try:
                fecha=datetime.strptime(datos.get('fecha',''),'%Y-%m-%d').date()
                llegada=datetime.strptime(datos.get('llegada',''),'%H:%M').time()
                salida=datetime.strptime(datos.get('salida',''),'%H:%M').time()
            except (ValueError,TypeError): raise ValidationError('Indique fecha y horas válidas.')
            if fecha<p.fecha_vigente or fecha>timezone.localdate() or salida<=llegada:
                raise ValidationError('La jornada debe ser posterior o igual a la fecha programada, no futura, y su salida posterior a la llegada. Registre por separado cada día.')
            JornadaLavado.objects.update_or_create(informe=informe,tecnico=t,fecha=fecha,defaults={'llegada':llegada,'salida':salida})
        elif accion=='retirar_jornada':
            j=informe.jornadas.filter(pk=datos.get('jornada_id') if str(datos.get('jornada_id','')).isdigit() else 0).first()
            tecnico=tecnico_usuario(user)
            if not j or not puede_preparar(user,p):
                raise PermissionDenied('Solo el responsable puede completar las jornadas del equipo.')
            if j.actividad_id:raise ValidationError('Esta jornada ya tiene informe enviado. Corrija las horas conservando su fecha e historial.')
            j.delete()
        elif accion=='enviar':
            if not informe.procedimiento.strip(): raise ValidationError('Guarde el procedimiento realmente realizado.')
            tanques=list(informe.tanques.all())
            if not tanques: raise ValidationError('Registre los tanques intervenidos.')
            for t in tanques:
                if t.tipo_agua not in dict(TanqueInformeLavado.TIPOS_AGUA):raise ValidationError(f'Indique el tipo de agua almacenada en {t.torre} · {t.tanque}.')
                if not t.trabajo_realizado.strip() or not t.estado_final.strip():
                    raise ValidationError(f'Complete trabajo realizado y estado final de {t.torre} · {t.tanque}.')
                etapas=set(t.fotos.filter(activa=True).values_list('etapa',flat=True))
                if etapas!={'ANTES','DURANTE','DESPUES'}:
                    raise ValidationError(f'Faltan fotografías de antes, durante o después en {t.torre} · {t.tanque}.')
            jornadas=list(informe.jornadas.select_related('tecnico').all())
            if set(p.tecnicos_asignados.values_list('pk',flat=True)) != {j.tecnico_id for j in jornadas} or not jornadas:
                raise ValidationError('Cada técnico asignado debe registrar su participación y horario real. Si cambió el equipo, solicite el ajuste a Coordinación.')
            from .informes_tecnicos import asignar_comprobante
            for j in jornadas:
                defaults=dict(tecnico=j.tecnico,cliente=p.cliente,servicio=p.servicio,tipo_actividad='LAVADO',
                    fecha=j.fecha,hora_llegada=j.llegada,hora_salida=j.salida,
                    diagnostico='Lavado programado; detalle en informe compartido.',labor_realizada=informe.procedimiento,
                    resultado='',registrado_por=user)
                if j.actividad_id:
                    a=j.actividad
                    for k,v in defaults.items():setattr(a,k,v)
                    a.save()
                else:
                    a=ActividadTecnico.objects.create(**defaults);j.actividad=a;j.save(update_fields=['actividad'])
                asignar_comprobante(a)
            informe.estado='REVISION';informe.enviado_por=user;informe.enviado_en=timezone.now()
            p.ejecutado=True;p.fecha_ejecucion=max(j.fecha for j in jornadas);p.actividad=jornadas[0].actividad
            p.aprobado=False;p.publicado_cliente=False
            p.save(update_fields=['ejecutado','fecha_ejecucion','actividad','aprobado','publicado_cliente','actualizado_en'])
            c=p.cliente
            if not c.fecha_ultimo_lavado or p.fecha_ejecucion>c.fecha_ultimo_lavado:
                c.fecha_ultimo_lavado=p.fecha_ejecucion;c.save(update_fields=['fecha_ultimo_lavado'])
            p.servicio.estado='ATENDIDA';p.servicio.save(update_fields=['estado'])
        else: raise ValidationError('Acción no válida.')
        registrar(p,user,accion.upper())
    informe.version+=1;informe.save()
    return informe
