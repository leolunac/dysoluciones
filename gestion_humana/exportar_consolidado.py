"""Dos hojas: total por trabajador para Nómina y visitas que lo respaldan."""
from io import BytesIO
from decimal import Decimal
from datetime import datetime
from zipfile import ZipFile,ZIP_DEFLATED
from xml.etree import ElementTree as ET
from openpyxl import Workbook
from openpyxl.styles import Font,PatternFill,Alignment,Border,Side
from openpyxl.worksheet.page import PageMargins
from openpyxl.workbook.properties import CalcProperties

MONEDA='"$" #,##0.00'


def datos_excel(datos):
    """Datos planos de los snapshots aprobados, sin recalcular sus tarifas."""
    salida=dict(mes=datos['mes_referencia'].strftime('%Y-%m'),desde=datos['desde'],hasta=datos['hasta'],
        pendientes=datos['pendientes_aprobacion'],sin_importe=datos['sin_importe'],grupos=[],filas=[])
    for g in datos['grupos']:
        tid=g['tecnico'].pk
        faltan_emergencias=any('pago_liquidacion' not in f['revision'].clasificacion for d in g['gasolina_dias'] for f in d['filas'])
        salida['grupos'].append(dict(id=tid,nombre=g['empleado'],documento=g['documento'],unidades=g['unidades'],
            incompleto_emergencias=faltan_emergencias,incompleto_transporte=g['gasolina'] is None))
        historicas=[f for d in g['gasolina_dias'] for f in d['filas'] if 'pago_liquidacion' not in f['revision'].clasificacion]
        for f in g['filas']+g['emergencias_filas']+historicas:
            r=f['revision'];em=r.contexto=='LLAMADO'
            minutos=r.clasificacion['minutos_emergencia_reconocidos'] if em else f['minutos']['EXTENDIDO']
            salida['filas'].append(dict(fecha=f['entrada'].date(),tecnico=g['tecnico'].nombre,unidad=r.actividad.cliente.nombre,
                informe=f'{r.actividad.numero_informe} / v{r.version}',concepto='Emergencia' if em else 'Horario extendido',
                horario=f"{f['entrada']:%H:%M} - {f['salida']:%d/%m %H:%M}",horas=Decimal(minutos)/Decimal(1440),valor=f['control'].valor if f['control'] and (not em or 'pago_liquidacion' in r.clasificacion) else None,id=tid))
        for d in g['gasolina_dias']:
            if not d['auxilios']:continue
            ids=', '.join(f['revision'].actividad.numero_informe for f in d['filas'])
            salida['filas'].append(dict(fecha=d['fecha'],tecnico=g['tecnico'].nombre,
                unidad=f"{d['emergencias']} emergencias del mismo día: {d['auxilios']} auxilio(s)",informe=ids,
                concepto='Transporte',horario='',horas=None,valor=d['total'],id=tid))
    salida['filas'].sort(key=lambda f:(f['id'],f['fecha'],f['concepto']=='Transporte',f['horario']))
    return salida


def _cachear(contenido,cache):
    """Incluye resultados de fórmulas para lectores de XLSX sin recálculo.

    Las fórmulas permanecen y Excel las recalcula si se edita el detalle.
    """
    ns='http://schemas.openxmlformats.org/spreadsheetml/2006/main'
    ET.register_namespace('',ns)
    destino=BytesIO()
    with ZipFile(BytesIO(contenido)) as origen,ZipFile(destino,'w',ZIP_DEFLATED) as z:
        for item in origen.infolist():
            raw=origen.read(item.filename)
            if item.filename in cache:
                root=ET.fromstring(raw)
                for c in root.iter('{'+ns+'}c'):
                    if c.get('r') not in cache[item.filename]:continue
                    valor=cache[item.filename][c.get('r')]
                    v=c.find('{'+ns+'}v')
                    if v is None:v=ET.SubElement(c,'{'+ns+'}v')
                    if isinstance(valor,str):c.set('t','str')
                    else:c.attrib.pop('t',None)
                    v.text=str(valor)
                raw=ET.tostring(root,encoding='utf-8')
            z.writestr(item,raw)
    return destino.getvalue()


def crear_consolidado(datos):
    return crear_libro(datos_excel(datos))


def crear_libro(datos):
    libro=Workbook();res=libro.active;res.title='Para Nomina'
    det=libro.create_sheet('Detalle de visitas')
    libro.calculation=CalcProperties(calcMode='autoNoTable',iterate=True,iterateCount=100,iterateDelta=.001,fullCalcOnLoad=True)
    def escribir(hoja,fila,columna,valores):
        for i,valor in enumerate(valores,columna):
            c=hoja.cell(fila,i,valor)
            if isinstance(valor,str):c.data_type='s'
    for hoja,titulo in ((res,'Liquidación para llevar a Nómina'),(det,'Visitas y transporte del período')):
        escribir(hoja,2,2,[titulo]);escribir(hoja,3,2,[hoja.title]);escribir(hoja,3,6,['D&S SOLUCIONES EN BOMBEO S.A.S.'])
        hoja.sheet_view.showGridLines=False;hoja.sheet_view.zoomScale=90
        hoja.column_dimensions['A'].width=2
        hoja.column_dimensions['J'].hidden=True
        hoja.sheet_properties.pageSetUpPr.fitToPage=True
        hoja.page_setup.orientation='landscape';hoja.page_setup.paperSize=hoja.PAPERSIZE_A4
        hoja.page_setup.fitToWidth=1;hoja.page_setup.fitToHeight=0
        hoja.page_margins=PageMargins(left=.25,right=.25,top=.25,bottom=.25,header=.1,footer=.1)
        hoja.sheet_properties.tabColor='0B526B'
        for col in range(2,10):hoja.cell(2,col).border=Border(bottom=Side(style='thin',color='B7D3DF'))
    corte=f"Mes {datos['mes']} / Atenciones del {datos['desde']:%d/%m/%Y} al {datos['hasta']:%d/%m/%Y}. Valores en COP."
    escribir(res,5,2,['TOTAL PARA LLEVAR A NÓMINA'])
    escribir(res,6,2,[corte])
    if datos['pendientes'] or datos['sin_importe']:
        escribir(res,7,2,[f"No incluidos: {datos['pendientes']} cálculos por aprobar y {datos['sin_importe']} atenciones sin importe."])
    else:escribir(res,7,2,['Importes aprobados sin pagar y transporte calculado.'])
    escribir(res,8,2,['Trabajador','Documento','Unidades','Horas extendidas','Valor extendido','Emergencias','Transporte','TOTAL PARA NÓMINA','ID técnico'])
    escribir(det,5,2,[corte]);escribir(det,6,2,['Fuente: revisiones guardadas de SIGOB. El transporte se suma una vez por técnico y día.'])
    escribir(det,8,2,['Fecha','Técnico','Unidad atendida','Informe / revisión','Concepto','Entrada / salida','Horas reconocidas','Valor COP','ID técnico'])
    for n,f in enumerate(datos['filas'],9):
        escribir(det,n,2,[f['fecha'],f['tecnico'],f['unidad'],f['informe'],f['concepto'],f['horario'],f['horas'],f['valor'] if f['valor'] is not None else 'PENDIENTE',f['id']])
    ultimo_det=max(9,8+len(datos['filas']));ultimo_res=max(9,8+len(datos['grupos']));total_res=ultimo_res+1
    cache={};montos={'Horario extendido':Decimal(0),'Emergencia':Decimal(0),'Transporte':Decimal(0)}
    totales=[];completos=True
    for n,g in enumerate(datos['grupos'],9):
        escribir(res,n,2,[g['nombre'],g['documento'],g['unidades']]);res.cell(n,10,g['id'])
        partes=[]
        minutos=sum((f['horas'] for f in datos['filas'] if f['id']==g['id'] and f['concepto']=='Horario extendido'),Decimal(0))
        res.cell(n,5,f'=SUMIFS(\'Detalle de visitas\'!$H$9:$H${ultimo_det},\'Detalle de visitas\'!$J$9:$J${ultimo_det},$J{n},\'Detalle de visitas\'!$F$9:$F${ultimo_det},"Horario extendido")');cache[f'E{n}']=minutos
        for col,tipo,incompleto in ((6,'Horario extendido',False),(7,'Emergencia',g['incompleto_emergencias']),(8,'Transporte',g['incompleto_transporte'])):
            valor=sum((f['valor'] for f in datos['filas'] if f['id']==g['id'] and f['concepto']==tipo and f['valor'] is not None),Decimal(0))
            if incompleto:
                escribir(res,n,col,['PENDIENTE']);partes.append(None)
            else:
                res.cell(n,col,f'=SUMIFS(\'Detalle de visitas\'!$I$9:$I${ultimo_det},\'Detalle de visitas\'!$J$9:$J${ultimo_det},$J{n},\'Detalle de visitas\'!$F$9:$F${ultimo_det},"{tipo}")')
                cache[f'{chr(64+col)}{n}']=valor;partes.append(valor)
            montos[tipo]+=valor
        # Regla de entrega: no presentar como pagable un total con un concepto pendiente.
        res.cell(n,9,f'=IF(COUNT(F{n}:H{n})=3,SUM(F{n}:H{n}),"PENDIENTE")')
        total=sum(partes,Decimal(0)) if None not in partes else 'PENDIENTE'
        cache[f'I{n}']=total;totales.append(total)
        if total=='PENDIENTE':completos=False
    if not datos['grupos']:escribir(res,9,2,['Sin atenciones elegibles en este corte.'])
    escribir(res,total_res,2,['TOTAL GENERAL'])
    for col in ('E','F','G','H'):
        res[f'{col}{total_res}']=f'=SUM({col}9:{col}{ultimo_res})' if col in ('E','F') else f'=IF(COUNT({col}9:{col}{ultimo_res})={len(datos["grupos"])},SUM({col}9:{col}{ultimo_res}),"PENDIENTE")'
        completa_col=col=='E' or all(res[f'{col}{n}'].data_type=='f' for n in range(9,8+len(datos['grupos'])+1))
        cache[f'{col}{total_res}']=sum((cache.get(f'{col}{n}',Decimal(0)) for n in range(9,ultimo_res+1)),Decimal(0)) if completa_col else 'PENDIENTE'
    res[f'I{total_res}']=f'=IF(COUNT(I9:I{ultimo_res})={len(datos["grupos"])},SUM(I9:I{ultimo_res}),"PENDIENTE")'
    cache[f'I{total_res}']=sum(totales,Decimal(0)) if completos else 'PENDIENTE'
    res['I5']=f'=I{total_res}';cache['I5']=cache[f'I{total_res}']
    escribir(res,total_res+2,2,['Total para incorporar a Nómina; este archivo no acredita un pago realizado.'])
    if not completos:escribir(res,total_res+3,2,['PENDIENTE: complete los valores faltantes antes de usar el total para Nómina.'])
    anchos_res={'B':32,'C':17,'D':10,'E':13,'F':18,'G':18,'H':17,'I':21}
    anchos_det={'B':13,'C':22,'D':42,'E':28,'F':20,'G':23,'H':14,'I':20}
    for hoja,anchos,fin in ((res,anchos_res,total_res+3),(det,anchos_det,ultimo_det)):
        for col,ancho in anchos.items():hoja.column_dimensions[col].width=ancho
        for fila in hoja.iter_rows(min_row=2,max_row=fin,min_col=2,max_col=10):
            for c in fila:
                c.font=Font(name='Calibri',size=10,color='172B3A')
                c.alignment=Alignment(vertical='center',wrap_text=True,horizontal='left')
                if c.row>=9 and c.column>=5:c.alignment=Alignment(vertical='center',wrap_text=True,horizontal='right')
        for c in hoja[2][1:9]:
            c.font=Font(name='Calibri',size=14,bold=True,color='0B526B');c.alignment=Alignment(vertical='center',wrap_text=False)
        hoja.row_dimensions[2].height=22;hoja.row_dimensions[3].height=14;hoja.row_dimensions[4].height=6
        for c in hoja[3][1:9]:c.alignment=Alignment(vertical='center',wrap_text=False)
        for c in hoja[8][1:10]:
            c.fill=PatternFill('solid',fgColor='E8EFF4');c.font=Font(name='Calibri',size=10,bold=True,color='173B50');c.alignment=Alignment(horizontal='center',vertical='center',wrap_text=True)
        hoja.row_dimensions[8].height=30
        for n in range(9,fin+1):hoja.row_dimensions[n].height=14
        if fin>=9:hoja.auto_filter.ref=f'B8:J{ultimo_res if hoja==res else ultimo_det}'
        hoja.print_options.horizontalCentered=True;hoja.print_area=f'B2:I{fin}'
    for n in range(9,ultimo_res+1):
        res[f'E{n}'].number_format='[h]:mm'
        res.row_dimensions[n].height=30 if len(str(res[f'B{n}'].value or ''))>32 else 14
        for col in ('F','G','H','I'):res[f'{col}{n}'].number_format=MONEDA
        res[f'I{n}'].fill=PatternFill('solid',fgColor='E2F0EB');res[f'I{n}'].font=Font(name='Calibri',size=10,bold=True,color='0B526B')
    for n in (5,total_res):
        for c in res[n][1:9]:c.font=Font(name='Calibri',size=10,bold=True,color='0B526B')
        res[f'I{n}'].fill=PatternFill('solid',fgColor='D8EBE5');res[f'I{n}'].number_format=MONEDA
    res[f'E{total_res}'].number_format='[h]:mm'
    for col in ('F','G','H'):res[f'{col}{total_res}'].number_format=MONEDA
    res.row_dimensions[5].height=24
    for n in (6,7,total_res+2,total_res+3):
        for c in res[n][1:9]:c.alignment=Alignment(vertical='center',wrap_text=False)
    for n in (5,6):
        for c in det[n][1:9]:c.alignment=Alignment(vertical='center',wrap_text=False)
    for n in range(9,ultimo_det+1):
        det[f'B{n}'].number_format='dd/mm/yyyy';det[f'H{n}'].number_format='[h]:mm';det[f'I{n}'].number_format=MONEDA
        det.row_dimensions[n].height=max(28,14*(1+len(str(det[f'D{n}'].value or ''))//40),14*(1+len(str(det[f'E{n}'].value or ''))//26))
        for col in ('D','E','F','G'):det[f'{col}{n}'].alignment=Alignment(vertical='center',wrap_text=True,horizontal='left')
    if len(datos['grupos'])>15:res.freeze_panes='F9';res.print_title_rows='1:8'
    det.freeze_panes='F9';det.print_title_rows='1:8'
    salida=BytesIO();libro.save(salida)
    return _cachear(salida.getvalue(),{'xl/worksheets/sheet1.xml':cache})
