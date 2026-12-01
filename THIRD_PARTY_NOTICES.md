# Third-party notices

This repository is licensed LGPL-2.1-or-later. The initial Python XER writer and mapping are selective adaptations of MPXJ (Jon Iles, copyright (c) Packwood Software 2023), under LGPL-2.1-or-later. No MPXJ runtime is bundled. The full LGPL 2.1 text is in LICENSE.

Upstream reference: https://github.com/joniles/mpxj/tree/63cdc4e8dd9eaa4c7b87158dcbd5fda77a04b671

Modified/translated 2026-12-01:
- `src/mpp_to_p6/xer.py`: selected table/column mappings and header/trailer from `src/main/java/org/mpxj/primavera/PrimaveraXERFileWriter.java` and `XerWriter.java`; calendar text grammar from `ProjectCalendarStructuredTextWriter.java` and `StructuredTextWriter.java`; codes from `RelationTypeHelper.java`, `ActivityTypeHelper.java`, `ActivityStatusHelper.java`, `TaskTypeHelper.java`, `ConstraintTypeHelper.java`, `PercentCompleteTypeHelper.java`, and `CalendarTypeHelper.java`. Exception epoch from `TableContextReader.java`. Restricted profile, explicit refusals, Python data model and validation differ from upstream.
- `src/mpp_to_p6/mspdi.py`: MSPDI field interpretation informed by `src/main/java/org/mpxj/mspdi/MSPDIReader.java`, `DatatypeConverter.java`, and `src/main/java/org/mpxj/RelationType.java`; simplified Python XML parsing and explicit admission rules.

Upstream Java files reviewed carry LGPL-2.1-or-later notices. Preserve these attributions when extending the port. No MPXJ fixture or third-party dependency code is copied.
