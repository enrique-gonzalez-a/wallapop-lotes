# Wallapop Lotes

Buscador de lotes de vendedores en Wallapop usando [Playwright](https://playwright.dev/).

El motivo de realizar el script es que debido a los gastos de envío más la comisión de Wallapop, comprar objetos de poco importe cada vez compensa menos. Por ejemplo un objeto que vale 10 eur, puede llegar a valer 17 eur sumando envío más comisiones. Solo compensa si creas lotes, o sea comprar 2 ó 3 objetos al mismo vendedor, creando un lote por los que solo pagas los gastos una vez.

El script busca anuncios que cumplan la búsqueda principal, filtra por valoraciones del vendedor y, para cada vendedor que pasa el filtro, usa el buscador interno de su perfil para encontrar anuncios complementarios. Cuando los encuentra, guarda el resultado en un CSV como **PACK DE 2** o **PACK DE 3**.

## Cómo funciona

1. Realiza la búsqueda principal con los filtros de precio y orden configurados, hace scroll y pulsa «Cargar más» hasta agotar los resultados o alcanzar `MAX_ANUNCIOS_PRINCIPAL`.
2. Entra en cada ficha y lee el número de valoraciones del vendedor; descarta los que no alcanzan `MIN_VALORACIONES`.
3. Abre el perfil del vendedor y busca `BUSQUEDA_2` (y `BUSQUEDA_3` si está definida) con el buscador propio del perfil.
4. Guarda en `lotes_wallapop.csv` cada pack detectado, con la URL del anuncio principal y los anuncios del vendedor.

## Requisitos

- Python 3.9 o superior
- Chromium instalado a través de Playwright

## Instalación

```bash
python3 -m pip install -r requirements.txt
python3 -m playwright install chromium
```

## Uso

```bash
python3 wallapop_lotes.py
```

La primera ejecución abre el navegador: acepta las cookies de Wallapop y pulsa Enter en la terminal para continuar (`HEADLESS = False`). El archivo `lotes_wallapop.csv` se crea o se amplía con cada ejecución.

## Configuración

Edita el bloque `CONFIGURACIÓN` al principio de `wallapop_lotes.py`:

| Variable | Descripción | Valor por defecto |
| --- | --- | --- |
| `BUSQUEDA_PRINCIPAL` | Búsqueda principal (lo que quieres comprar) | `"forro polar hombre M"` |
| `BUSQUEDA_2` | Término que debe tener el vendedor para el pack | `"abrigo M"` |
| `BUSQUEDA_3` | Segundo término opcional (vacío = desactivado) | `""` |
| `PRECIO_MAX` / `PRECIO_MIN` | Rango de precio en € para la búsqueda principal | `20` / `None` |
| `ORDEN` | `"most_relevance"`, `"newest"` o `"price_low_to_high"` | `"most_relevance"` |
| `LATITUD` / `LONGITUD` | Coordenadas opcionales para acotar la zona | `None` |
| `SOLO_CON_ENVIO` | Ignorar anuncios sin «Envío disponible» | `True` |
| `MIN_VALORACIONES` | Valoraciones mínimas del vendedor | `2` |
| `DESCARTAR_SI_DESCONOCIDO` | Descartar si no se detectan las valoraciones | `False` |
| `MAX_ANUNCIOS_PRINCIPAL` | Límite de anuncios principales a revisar | `240` |
| `MAX_ANUNCIOS_POR_PERFIL` | Límite de anuncios por perfil | `100` |
| `FILTRAR_TITULO_EN_PERFIL` | Exigir todas las palabras del término en el título | `True` |
| `PAUSA_MIN` / `PAUSA_MAX` | Pausa aleatoria entre acciones (segundos) | `3` / `5` |
| `HEADLESS` | Ejecutar sin mostrar el navegador | `False` |
| `ARCHIVO_CSV` | Fichero de salida | `"lotes_wallapop.csv"` |
| `CARPETA_DEBUG` | Carpeta de capturas en caso de error | `"debug"` |

## Salida

`lotes_wallapop.csv` (separado por `;`, con BOM UTF-8 para Excel) contiene las columnas:

`tipo_pack`, `vendedor`, `valoraciones`, `anuncio_principal`, `otros_anuncios`

Si falla la detección de valoraciones o del buscador del perfil, se guardan hasta 3 capturas y su HTML en `debug/` para facilitar el diagnóstico.

## Aviso de uso responsable

Este proyecto es una herramienta de uso personal y educativo. Automatiza la navegación por un sitio web de terceros: úsalo con moderación, respeta las condiciones de uso de Wallapop y no lo emplees para extracción masiva ni fines comerciales. El autor no se hace responsable de cambios en la web que puedan alterar su funcionamiento.

## Licencia

[MIT](LICENSE)
