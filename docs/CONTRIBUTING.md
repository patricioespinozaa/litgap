# Contribuir a litgap

## Entorno de desarrollo

```bash
python -m venv .venv && source .venv/bin/activate   # o .venv\Scripts\activate en Windows
pip install -e ".[dev]"
cp .env.example .env
```

## Correr los tests

```bash
python -m pytest tests/ -q
```

Los tests no requieren red ni API keys: Los backends LLM se reemplazan
por dobles deterministas (ver tests/conftest.py). Toda contribucion debe
mantener esa propiedad; si un cambio necesita llamadas reales, debe ir
detras de un flag y con un doble para CI.

## Reglas del proyecto

- Ninguna salida de LLM se persiste sin pasar por la validacion mecanica
  correspondiente (verificacion de citas o anclaje por uid). Ver
  docs/design-decisions.md, punto 2.
- Solo se descargan PDFs de acceso abierto declarado por la fuente.
- Estilo: ruff con la configuracion del pyproject.toml.

## Donde ayudar

Issues etiquetados como good-first-issue, y las limitaciones conocidas
listadas en docs/design-decisions.md, punto 7.
