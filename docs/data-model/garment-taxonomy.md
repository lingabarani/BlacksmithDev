# Garment Taxonomy Reference

## Purpose

This document defines the controlled vocabulary for garment classification used throughout the Blacksmith Fashion Trends Bridge system. The taxonomy is a 4-level hierarchy — Categoría, Posición, Subcategoría, and Tipo de prenda — that governs how the Bedrock prompt classifies each scraped garment and how the aggregation pipeline groups, filters, and surfaces trend data. Every garment processed by the system must resolve to a valid leaf node in this taxonomy; any classification that does not match a listed combination is treated as unclassifiable and excluded from trend aggregations. This document is the single source of truth for both engineering (schema validation, pipeline filters) and business (report dimensions, taxonomy evolution requests).

---

## Taxonomy Hierarchy Diagram

```
Garment Taxonomy
├── Level 1: Categoría
│   ├── Hombre
│   ├── Mujer
│   └── Infantil
│
├── Level 2: Posición
│   ├── Prenda superior
│   ├── Prenda inferior
│   └── Calzado
│
├── Level 3: Subcategoría
│   ├── Ropa exterior          (applies to Prenda superior and Prenda inferior)
│   ├── Ropa interior          (applies to Prenda superior and Prenda inferior)
│   └── (none)                 (Calzado has no subcategory — classifies directly to Tipo de prenda)
│
└── Level 4: Tipo de prenda
    └── (specific garment types — see tables below)
```

---

## Full Taxonomy Tables

### Hombre

| Posición | Subcategoría | Tipo de prenda |
|---|---|---|
| Prenda superior | Ropa exterior | Buzo, Camisas, Camisetas, Chaquetas, Conjunto, Polo, Shorts, Sudadera, Vestidos de baño |
| Prenda superior | Ropa interior | Buzo, Camisetas, Top |
| Prenda inferior | Ropa exterior | Jeans, Joggers, Leggins, Overol, Pantalones, Shorts |
| Prenda inferior | Ropa interior | Bermudas, Boxer, Calcetines, Pantalones, Pijamas, Shorts |
| Calzado | — | Botas, Sandalias, Tenis, Zapatos |

### Mujer

| Posición | Subcategoría | Tipo de prenda |
|---|---|---|
| Prenda superior | Ropa exterior | Bermudas, Bodys, Buzo, Camisas, Camisetas, Chaquetas, Conjunto, Crop tops, Polo, Shorts, Sudadera, Top, Vestidos de baño |
| Prenda superior | Ropa interior | Bodys, Boxer, Brassier, Buzo, Calcetines, Camisas, Camisetas, Conjunto, Crop tops, Panties, Pijamas, Shorts, Top |
| Prenda inferior | Ropa exterior | Faldas, Jeans, Joggers, Leggins, Overol, Pantalones, Shorts, Vestidos |
| Prenda inferior | Ropa interior | Leggins, Pantalones, Vestidos |
| Calzado | — | Botas, Sandalias, Tenis, Zapatos |

### Infantil

| Posición | Subcategoría | Tipo de prenda |
|---|---|---|
| Prenda superior | Ropa exterior | Bermudas, Bodys, Buzo, Camisas, Camisetas, Chaquetas, Conjunto, Crop tops, Polo, Shorts, Sudadera, Top, Vestidos de baño |
| Prenda superior | Ropa interior | Bodys, Boxer, Brassier, Buzo, Calcetines, Camisetas, Conjunto, Overol, Panties, Pijamas, Shorts, Top |
| Prenda inferior | Ropa exterior | Faldas, Jeans, Joggers, Leggins, Pijamas, Pantalones, Shorts, Vestidos |
| Prenda inferior | Ropa interior | Pantalones, Vestidos |
| Calzado | — | Botas, Sandalias, Tenis, Zapatos |

---

## Valid Combinations Matrix

This matrix summarises which Posición and Subcategoría levels are valid for each Categoría. All three Categorías support the same structure; the variation is only in the set of Tipo de prenda values at Level 4 (see the tables above).

| Categoría | Posición | Subcategoría required? |
|---|---|---|
| Hombre | Prenda superior | Yes — Ropa exterior or Ropa interior |
| Hombre | Prenda inferior | Yes — Ropa exterior or Ropa interior |
| Hombre | Calzado | No — classifies directly to Tipo de prenda |
| Mujer | Prenda superior | Yes — Ropa exterior or Ropa interior |
| Mujer | Prenda inferior | Yes — Ropa exterior or Ropa interior |
| Mujer | Calzado | No — classifies directly to Tipo de prenda |
| Infantil | Prenda superior | Yes — Ropa exterior or Ropa interior |
| Infantil | Prenda inferior | Yes — Ropa exterior or Ropa interior |
| Infantil | Calzado | No — classifies directly to Tipo de prenda |

**Rule:** A classification tuple is valid if and only if:
1. Categoría is one of: `Hombre`, `Mujer`, `Infantil`
2. Posición is one of: `Prenda superior`, `Prenda inferior`, `Calzado`
3. If Posición is `Calzado`, Subcategoría must be absent (null / empty string)
4. If Posición is `Prenda superior` or `Prenda inferior`, Subcategoría must be `Ropa exterior` or `Ropa interior`
5. Tipo de prenda must appear in the corresponding row of the table for that Categoría

---

## Usage Notes

### Bedrock Prompt — `garment_type` Field

The Bedrock classification prompt instructs the model to return a structured JSON object with four fields:

```json
{
  "categoria":      "<Hombre | Mujer | Infantil>",
  "posicion":       "<Prenda superior | Prenda inferior | Calzado>",
  "subcategoria":   "<Ropa exterior | Ropa interior | null>",
  "tipo_de_prenda": "<value from the taxonomy table>"
}
```

The prompt provides the full valid-combinations list inline so the model can self-validate before returning a result. Any response where `tipo_de_prenda` is not present in this document for the given combination must be treated as a classification failure and routed to the manual-review queue rather than written to the main dataset.

### Aggregation Pipeline

The pipeline uses this taxonomy as its primary filter hierarchy. Queries are always scoped from Level 1 down — you cannot aggregate across categories without explicitly including all three. The typical query pattern is:

```
categoria → posicion → subcategoria → tipo_de_prenda → [metric]
```

Where `subcategoria` is omitted automatically when `posicion = Calzado`. Pipeline implementations must handle the 3-level path (`categoria / posicion / tipo_de_prenda`) and the 4-level path (`categoria / posicion / subcategoria / tipo_de_prenda`) as distinct valid shapes. Filtering by a node at any level includes all descendant nodes.

### Adding New Garment Types

To add a new `Tipo de prenda` to an existing combination:
1. Verify the new type does not already exist under a different name in the same row (e.g. a synonym).
2. Add the value to the correct row in the tables above.
3. Update the Bedrock prompt's inline taxonomy list in the same change.
4. Increment the taxonomy version (see below).
5. Re-run the classification backfill script against any historical records that may match the new type.

To add a new Posición or Subcategoría, treat it as a schema change and involve both the engineering lead and the business team before proceeding.

---

## Taxonomy Versioning

**Current version: 1.0**

| Version | Date | Change |
|---|---|---|
| 1.0 | 2026-07-09 | Initial release — 3 categorías, 3 posiciones, 2 subcategorías, full tipo de prenda set |

Versioning follows a simple integer scheme: increment the minor version (1.0 → 1.1) when adding or renaming Tipo de prenda values within existing combinations; increment the major version (1.x → 2.0) when adding or removing Posición or Subcategoría levels, or when restructuring the hierarchy in any way that would invalidate existing stored classifications.

The taxonomy version is stored in the pipeline configuration and must be written alongside every classified record so that future schema migrations can identify which records were classified under which version.
