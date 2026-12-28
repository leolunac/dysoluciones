"""Exportación del tablero; importes y horas numéricos, solo última revisión."""
from io import BytesIO
from decimal import Decimal
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.chart import BarChart, Reference


def crear_excel(filas,kpis,tecnicos,mensual,pagos,filtros):
    libro=Workbook();res=libro.active;res.title='Resumen'
    res.append(['SIGOB - Horario extendido y emergencias, COP'])
    res.append(['Periodo por fecha de pago' if filtros.get('base_fecha')=='PAGO' else 'Periodo por atención verificada',str(filtros.get('desde') or 'Sin inicio'),str(filtros.get('hasta') or 'Sin fin')])
    res.append(['Técnico',str(filtros.get('tecnico') or 'Todos'),'Modalidad',filtros.get('modalidad') or 'Todas','Estado',filtros.get('estado') or 'Todos'])
    res.append(['Solo última revisión de cada informe. Calculado no significa pagado.'])
    res.append(['Indicador','Valor'])
    for etiqueta,clave in [('Informes','informes'),('Minutos extendidos','minutos_extendido'),('Calculado COP','calculado'),('Pendiente aprobación COP','pendiente'),('Aprobado sin pagar COP','aprobado'),('Pagado COP','pagado'),('Informes sin importe','sin_importe')]:res.append([etiqueta,kpis[clave]])
    res.append(['Incluye importes de emergencia calculados con parámetros. El transporte se consulta en el consolidado mensual.'])
    det=libro.create_sheet('Detalle')
    det.append(['Informe','Versión','Fecha reportada','Llegada reportada','Salida reportada','Modalidad reportada','Técnico','Unidad','Entrada verificada','Salida verificada','Modalidad verificada','Minutos normales','Minutos extendidos','Minutos emergencia','Sueldo utilizado COP','Importe calculado COP','Estado','Aprobado COP','Pagado COP','Fecha pago','Referencia pago','Revisado por','Fecha revisión','Soporte sueldo','Informe archivado de prueba'])
    for f in filas:
        r=f['revision'];c=f['control'];a=r.reporte_original
        det.append([r.actividad.numero_informe,r.version,a.get('fecha'),a.get('hora_llegada'),a.get('hora_salida'),a.get('modalidad'),r.actividad.tecnico.nombre,r.actividad.cliente.nombre,f['entrada'].replace(tzinfo=None),f['salida'].replace(tzinfo=None),r.get_contexto_display(),f['minutos'].get('NORMAL',0),f['minutos'].get('EXTENDIDO',0),f['minutos'].get('EMERGENCIA',0),Decimal(f['salario']) if f['salario'] else None,f['valor'],f['etiqueta'],c.valor if c and c.estado=='APROBADO' else None,c.valor if c and c.estado=='PAGADO' else None,c.fecha_pago if c else None,c.referencia_pago if c else '',r.revisado_por.get_username(),r.creado.astimezone(f['entrada'].tzinfo).replace(tzinfo=None),f['pago'].get('soporte',''),'Sí' if r.actividad.archivada_prueba_en else 'No'])
    por=libro.create_sheet('Por tecnico');por.append(['Técnico','Minutos extendidos','Calculado COP','Pendiente COP','Aprobado sin pagar COP','Pagado COP'])
    for t in tecnicos:por.append([t['nombre'],t['minutos'],t['calculado'],t['pendiente'],t['aprobado'],t['pagado']])
    mes=libro.create_sheet('Por mes');mes.append(['Mes atención','Calculado COP'])
    for m in mensual:mes.append([m['mes'],m['valor']])
    caja=libro.create_sheet('Pagos por fecha');caja.append(['Mes de pago real','Pagado COP'])
    for m in pagos:caja.append([m['mes'],m['valor']])
    caja.cell(caja.max_row+2,1,'Solo pagos de las atenciones incluidas en los filtros del tablero; no corresponde a toda la nómina.')
    if mensual:
        graf=BarChart();graf.title='Calculado por mes de atención';graf.y_axis.title='COP';graf.add_data(Reference(mes,min_col=2,min_row=1,max_row=len(mensual)+1),titles_from_data=True);graf.set_categories(Reference(mes,min_col=1,min_row=2,max_row=len(mensual)+1));res.add_chart(graf,'D6')
    if pagos:
        graf=BarChart();graf.title='Pagado por mes de pago real';graf.y_axis.title='COP';graf.add_data(Reference(caja,min_col=2,min_row=1,max_row=len(pagos)+1),titles_from_data=True);graf.set_categories(Reference(caja,min_col=1,min_row=2,max_row=len(pagos)+1));res.add_chart(graf,'D22')
    for hoja in libro:
        hoja.freeze_panes='A2';hoja.sheet_view.showGridLines=False
        if hoja!=res:hoja.auto_filter.ref=hoja.dimensions
        for celda in hoja[1]:celda.fill=PatternFill('solid',fgColor='0B526B');celda.font=Font(name='Calibri',bold=True,color='FFFFFF')
        for fila in hoja:
            for c in fila:
                if isinstance(c.value,str):c.data_type='s'  # Nombres/referencias nunca se convierten en fórmulas.
                if c.row>1:c.font=Font(name='Calibri',size=11)
                c.alignment=Alignment(vertical='top',wrap_text=True)
        for col in hoja.columns:
            from openpyxl.utils import get_column_letter
            letra=get_column_letter(col[0].column)
            hoja.column_dimensions[letra].width=min(48,max(18,max(len(str(c.value or '')) for c in col)+2))
    # Altura explícita para mantener títulos y textos de soporte legibles.
    import math
    for hoja in libro:
        for fila in hoja:
            lineas=max((math.ceil(len(str(c.value or '')) / max(12, hoja.column_dimensions[c.column_letter].width - 2)) for c in fila),default=1)
            hoja.row_dimensions[fila[0].row].height=max(24,min(150,lineas*16))
    res.column_dimensions['A'].width=44
    res.column_dimensions['B'].width=24
    res.row_dimensions[1].height=30
    res.row_dimensions[3].height=42
    res.row_dimensions[4].height=42
    res.row_dimensions[13].height=42
    for fila in det.iter_rows(min_row=2):
        for col in (9,10,23):fila[col-1].number_format='dd/mm/yyyy hh:mm'
        fila[19].number_format='dd/mm/yyyy'
        for col in (15,16,18,19):fila[col-1].number_format='#,##0.00'
    for hoja,cols in [(por,(3,4,5,6)),(mes,(2,)),(caja,(2,))]:
        for fila in hoja.iter_rows(min_row=2):
            for c in cols:
                if c<=len(fila) and isinstance(fila[c-1].value,(int,float,Decimal)):fila[c-1].number_format='#,##0.00'
    for n in range(8,12):res.cell(n,2).number_format='#,##0.00'
    salida=BytesIO();libro.save(salida);return salida.getvalue()
