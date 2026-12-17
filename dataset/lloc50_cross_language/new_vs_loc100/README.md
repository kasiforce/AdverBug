# Nonoverlapping LLOC≥50 targets

Source: `dataset/lloc50_cross_language/{python,java,js}/*.json` (active selected targets).

Excluded when `(src_file, start_line, name)` matches a target in `dataset/loc_ge_100_out_3_loose/<language>/<project>.json`. Projects absent from the older dataset have zero overlaps. All retained records are copied unchanged.
