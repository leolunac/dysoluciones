"""Presentación corporativa del informe externo, sin identidades ni horarios internos."""
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape
from django.conf import settings
from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT, TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.platypus import SimpleDocTemplate,Paragraph,Spacer,Table,TableStyle,Image,KeepTogether,PageBreak

NAVY=colors.HexColor('#123F5A')
TEAL=colors.HexColor('#087E91')
INK=colors.HexColor('#26485C')
PALE=colors.HexColor('#EFF5F8')
LINE=colors.HexColor('#D7E4EB')


def logo_corporativo():
    candidatos=[Path(settings.BASE_DIR)/'static'/'img'/'logo_dys.png']
    if getattr(settings,'STATIC_ROOT',None):candidatos.append(Path(settings.STATIC_ROOT)/'img'/'logo_dys.png')
    for ruta in candidatos:
        if ruta.is_file():return ruta
    try:
        from django.contrib.staticfiles import finders
        encontrado=finders.find('img/logo_dys.png')
        if encontrado:return Path(encontrado)
    except (LookupError,RuntimeError):pass
    return None


def construir_pdf(informe):
    salida=BytesIO();estilos=getSampleStyleSheet()
    estilos.add(ParagraphStyle(name='CeldaLavado',fontName='Helvetica',fontSize=9.5,leading=14,textColor=INK,spaceAfter=5))
    estilos.add(ParagraphStyle(name='ClienteLavado',fontName='Helvetica-Bold',fontSize=13,leading=18,textColor=NAVY))
    estilos.add(ParagraphStyle(name='EtiquetaLavado',fontName='Helvetica-Bold',fontSize=7.5,leading=11,textColor=TEAL))
    estilos.add(ParagraphStyle(name='SeccionLavado',fontName='Helvetica-Bold',fontSize=10.5,leading=15,textColor=NAVY,spaceBefore=12,spaceAfter=8,keepWithNext=True))
    estilos.add(ParagraphStyle(name='PieFotoLavado',fontName='Helvetica',fontSize=8,leading=11,textColor=INK,alignment=TA_LEFT))
    estilos.add(ParagraphStyle(name='EtapaLavado',fontName='Helvetica-Bold',fontSize=9,leading=12,textColor=colors.white))
    estilos.add(ParagraphStyle(name='ContextoLavado',fontName='Helvetica',fontSize=8,leading=11,textColor=INK))
    def texto(valor,estilo='CeldaLavado'):
        return Paragraph(escape(str(valor or 'No registrado')).replace('\n','<br/>'),estilos[estilo])
    p=informe.programacion;ancho=174*mm;logo=logo_corporativo()
    jornadas=list(informe.jornadas.order_by('fecha'))
    periodo='No registrado'
    if jornadas:
        inicio=jornadas[0].fecha;fin=jornadas[-1].fecha
        periodo=f'{inicio:%d/%m/%Y}' if inicio==fin else f'{inicio:%d/%m/%Y} al {fin:%d/%m/%Y}'
    revision=getattr(informe,'aprobado_en',None)
    fecha_informe=timezone.localtime(revision).date() if revision else timezone.localdate()
    def dato(etiqueta,valor):return [texto(etiqueta,'EtiquetaLavado'),texto(valor)]
    story=[texto('01  INFORMACIÓN DEL SERVICIO','SeccionLavado')]
    tarjeta=Table([[texto(p.cliente.nombre,'ClienteLavado')],
        [texto('Limpieza y desinfección de tanques de almacenamiento de agua.')]],colWidths=[ancho])
    tarjeta.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,-1),PALE),('BOX',(0,0),(-1,-1),.6,LINE),
        ('LEFTPADDING',(0,0),(-1,-1),12),('RIGHTPADDING',(0,0),(-1,-1),12),
        ('TOPPADDING',(0,0),(-1,0),12),('BOTTOMPADDING',(0,-1),(-1,-1),10)]))
    story += [tarjeta,Spacer(1,4*mm)]
    datos=Table([[dato('CONTACTO',informe.contacto),dato('UBICACIÓN',informe.ubicacion)],
        [dato('FECHA DEL SERVICIO',periodo),dato('FECHA PROGRAMADA',f'{p.fecha_vigente:%d/%m/%Y}')],
        [dato('INFORME',f'LAV-{p.pk:06d}'),dato('FECHA DEL INFORME',f'{fecha_informe:%d/%m/%Y}')]],colWidths=[ancho/2,ancho/2])
    datos.setStyle(TableStyle([('VALIGN',(0,0),(-1,-1),'TOP'),('BOX',(0,0),(-1,-1),.6,LINE),
        ('INNERGRID',(0,0),(-1,-1),.4,LINE),('LEFTPADDING',(0,0),(-1,-1),10),
        ('RIGHTPADDING',(0,0),(-1,-1),10),('TOPPADDING',(0,0),(-1,-1),8),('BOTTOMPADDING',(0,0),(-1,-1),5)]))
    story += [datos,texto('02  PROCEDIMIENTO REALIZADO','SeccionLavado'),texto(informe.procedimiento)]
    if informe.observaciones:story += [texto('03  OBSERVACIONES Y RECOMENDACIONES','SeccionLavado'),texto(informe.observaciones)]
    tanques=list(informe.tanques.all())
    if tanques:story.append(texto('04  TANQUES INTERVENIDOS','SeccionLavado'))
    for tanque in tanques:
        story.extend([texto(f'{tanque.torre} · {tanque.tanque}','ClienteLavado'),Spacer(1,2*mm)])
        for titulo,valor in [('Tipo de agua almacenada',tanque.get_tipo_agua_display() if tanque.tipo_agua else 'No registrado'),('Capacidad',tanque.capacidad),('Estado inicial',tanque.estado_inicial),('Trabajo realizado',tanque.trabajo_realizado),('Estado final',tanque.estado_final)]:
            if valor:
                story.append(Paragraph('<b>'+escape(titulo)+':</b> '+escape(str(valor)).replace('\n','<br/>'),estilos['CeldaLavado']))
        story.append(Spacer(1,3*mm))
    story += [Spacer(1,4*mm),texto('El registro fotográfico se presenta en las páginas siguientes, por torre o zona, tanque y etapa.','ContextoLavado')]
    archivos=[];ultima_fila=None
    for tanque in tanques:
        contexto=f'{tanque.torre} · {tanque.tanque}'
        story += [PageBreak(),texto('REGISTRO FOTOGRÁFICO','SeccionLavado'),texto(contexto,'ClienteLavado'),Spacer(1,4*mm)]
        for etapa,label in [('ANTES','ANTES DEL LAVADO'),('DURANTE','DURANTE EL LAVADO'),('DESPUES','DESPUÉS DEL LAVADO')]:
            fotos=list(tanque.fotos.filter(activa=True,etapa=etapa).order_by('orden','pk'))
            barra=Table([[texto(label,'EtapaLavado')]],colWidths=[ancho])
            barra.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,-1),NAVY if etapa=='ANTES' else TEAL),
                ('LEFTPADDING',(0,0),(-1,-1),8),('TOPPADDING',(0,0),(-1,-1),5),('BOTTOMPADDING',(0,0),(-1,-1),5)]))
            for indice in range(0,len(fotos),2):
                tarjetas=[]
                for numero,foto in enumerate(fotos[indice:indice+2],indice+1):
                    archivo=foto.archivo.open('rb');archivos.append(archivo)
                    im=Image(archivo);im._restrictSize(76*mm,35*mm)
                    pie=f'Foto {numero:02d} · {foto.descripcion or contexto}'
                    tarjeta=Table([[im],[texto(pie,'PieFotoLavado')]],colWidths=[84*mm],rowHeights=[39*mm,None])
                    tarjeta.setStyle(TableStyle([('BOX',(0,0),(-1,-1),.5,LINE),
                        ('BACKGROUND',(0,0),(-1,0),colors.HexColor('#F7FAFC')),('ALIGN',(0,0),(-1,0),'CENTER'),
                        ('VALIGN',(0,0),(-1,0),'MIDDLE'),('LEFTPADDING',(0,0),(-1,-1),6),('RIGHTPADDING',(0,0),(-1,-1),6),
                        ('TOPPADDING',(0,1),(-1,1),6),('BOTTOMPADDING',(0,1),(-1,1),7)]))
                    tarjetas.append(tarjeta)
                if len(tarjetas)==1:tarjetas.append('')
                fila=Table([[tarjetas[0],'',tarjetas[1]]],colWidths=[84*mm,6*mm,84*mm])
                fila.setStyle(TableStyle([('VALIGN',(0,0),(-1,-1),'TOP'),('LEFTPADDING',(0,0),(-1,-1),0),('RIGHTPADDING',(0,0),(-1,-1),0)]))
                titulo=barra if indice==0 else texto(f'{contexto} · {label} (continuación)','ContextoLavado')
                ultima_fila=[titulo,Spacer(1,2*mm),fila,Spacer(1,3*mm)]
                story.append(KeepTogether(ultima_fila))
    firmante=getattr(informe,'aprobado_por',None)
    if firmante:
        from .firmas_lavados import cargo_revisor
        nombre=informe.firma_nombre or firmante.get_full_name().strip() or firmante.username
        cargo=informe.firma_cargo or cargo_revisor(firmante)
        bloque=[Spacer(1,7*mm),texto('REVISADO Y APROBADO POR','SeccionLavado')]
        if informe.firma_imagen:
            archivo=informe.firma_imagen.open('rb');archivos.append(archivo)
            firma=Image(archivo);firma._restrictSize(60*mm,23*mm);firma.hAlign='LEFT';bloque.extend([firma,Spacer(1,2*mm)])
        bloque.extend([texto(nombre,'ClienteLavado'),texto(cargo),texto('D&S Soluciones en Bombeo S.A.S.','ContextoLavado')])
        if ultima_fila is not None:story[-1]=KeepTogether(ultima_fila+bloque)
        else:story.append(KeepTogether(bloque))
    def pagina(canvas,doc):
        w,h=A4;canvas.saveState()
        if logo:
            canvas.drawImage(ImageReader(str(logo)),18*mm,h-41*mm,width=28*mm,height=28*mm,preserveAspectRatio=True,anchor='c',mask='auto')
        else:
            canvas.setFillColor(NAVY);canvas.setFont('Helvetica-Bold',22);canvas.drawString(18*mm,h-27*mm,'D&S')
        canvas.setFillColor(NAVY);canvas.setFont('Helvetica-Bold',9)
        canvas.drawRightString(w-18*mm,h-16*mm,'D&S SOLUCIONES EN BOMBEO S.A.S.')
        canvas.setFont('Helvetica-Bold',14);canvas.drawRightString(w-18*mm,h-24*mm,'INFORME DE LAVADO')
        canvas.setFont('Helvetica',10);canvas.drawRightString(w-18*mm,h-30*mm,'Y DESINFECCIÓN DE TANQUES')
        canvas.setFont('Helvetica',8);canvas.drawRightString(w-18*mm,h-37*mm,f'LAV-{p.pk:06d}  |  Informe revisado')
        canvas.setStrokeColor(TEAL);canvas.setLineWidth(1.5);canvas.line(18*mm,h-45*mm,w-18*mm,h-45*mm)
        canvas.setStrokeColor(LINE);canvas.setLineWidth(.6);canvas.line(18*mm,17*mm,w-18*mm,17*mm)
        canvas.setFillColor(INK);canvas.setFont('Helvetica',7)
        cliente=str(p.cliente.nombre)
        while canvas.stringWidth(cliente,'Helvetica',7)>135*mm:cliente=cliente[:-4]+'...'
        canvas.drawString(18*mm,12*mm,cliente)
        canvas.drawRightString(w-18*mm,12*mm,f'Página {doc.page}')
        canvas.restoreState()
    try:
        SimpleDocTemplate(salida,pagesize=A4,leftMargin=18*mm,rightMargin=18*mm,topMargin=49*mm,bottomMargin=22*mm,
            title=f'Informe de lavado LAV-{p.pk:06d}',author='D&S Soluciones en Bombeo S.A.S.').build(story,onFirstPage=pagina,onLaterPages=pagina)
    finally:
        for archivo in archivos:archivo.close()
    return salida.getvalue()
