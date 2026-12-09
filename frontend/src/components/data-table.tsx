"use client";

import {
  columnFilteringFeature,
  createFilteredRowModel,
  createPaginatedRowModel,
  createSortedRowModel,
  filterFn_includesString,
  globalFilteringFeature,
  rowPaginationFeature,
  rowSortingFeature,
  sortFn_alphanumeric,
  sortFn_basic,
  tableFeatures,
  useTable,
  type ColumnDef,
} from "@tanstack/react-table";
import { ArrowDown, ArrowUp, ChevronLeft, ChevronRight, Search } from "lucide-react";
import { useMemo, type ReactNode } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { fmt } from "@/lib/format";
import { cn } from "@/lib/utils";

const features = tableFeatures({
  columnFilteringFeature,
  rowSortingFeature,
  globalFilteringFeature,
  rowPaginationFeature,
  sortedRowModel: createSortedRowModel(),
  filteredRowModel: createFilteredRowModel(),
  paginatedRowModel: createPaginatedRowModel(),
  sortFns: { alphanumeric: sortFn_alphanumeric, basic: sortFn_basic },
  filterFns: { includesString: filterFn_includesString },
});

type Row = Record<string, unknown>;

export interface DataTableProps {
  columns: string[];
  rows: unknown[][] | Row[];
  masked?: string[];
  pageSize?: number;
  searchable?: boolean;
  dense?: boolean;
  renderCell?: (column: string, value: unknown, row: Row) => ReactNode;
  onRowClick?: (row: Row) => void;
  emptyText?: string;
  toolbar?: ReactNode;
}

/** Generic sortable / filterable / paginated table built on TanStack Table v9. */
export function DataTable({
  columns,
  rows,
  masked = [],
  pageSize = 10,
  searchable = true,
  dense = true,
  renderCell,
  onRowClick,
  emptyText = "No rows",
  toolbar,
}: DataTableProps) {
  const data = useMemo<Row[]>(
    () =>
      (rows as unknown[]).map((r) =>
        Array.isArray(r) ? Object.fromEntries(columns.map((c, i) => [c, r[i]])) : (r as Row),
      ),
    [rows, columns],
  );
  const maskedNames = useMemo(() => new Set(masked.map((m) => m.split(".").pop())), [masked]);

  const columnDefs = useMemo<ColumnDef<typeof features, Row>[]>(
    () =>
      columns.map((c) => ({
        id: c,
        accessorFn: (row: Row) => row[c] as never,
        header: c,
        sortFn: "basic",
        cell: (info) => (renderCell ? renderCell(c, info.getValue(), info.row.original) : fmt.cell(info.getValue())),
      })),
    [columns, renderCell],
  );

  const table = useTable({
    features,
    columns: columnDefs,
    data,
    globalFilterFn: "includesString",
    initialState: { pagination: { pageIndex: 0, pageSize } },
  });

  const rowModel = table.getRowModel().rows;
  const total = table.getFilteredRowModel().rows.length;
  const state = table.state;

  return (
    <div className="space-y-2">
      {(searchable || toolbar) && (
        <div className="flex items-center gap-2">
          {searchable && (
            <div className="relative w-64">
              <Search className="pointer-events-none absolute top-1/2 left-2 size-3.5 -translate-y-1/2 text-muted-foreground" />
              <Input
                value={String(state.globalFilter ?? "")}
                onChange={(e) => table.setGlobalFilter(e.target.value)}
                placeholder="Filter rows…"
                aria-label="Filter rows"
                className="h-7 pl-7 text-xs"
              />
            </div>
          )}
          <span className="text-xs text-muted-foreground tabular-nums">{fmt.int(total)} rows</span>
          <div className="ml-auto flex items-center gap-2">{toolbar}</div>
        </div>
      )}
      <div className="scrollbar-thin overflow-auto rounded-md border">
        <table className="w-full text-xs">
          <thead className="bg-muted/40">
            {table.getHeaderGroups().map((hg) => (
              <tr key={hg.id}>
                {hg.headers.map((h) => {
                  const sorted = h.column.getIsSorted();
                  return (
                    <th key={h.id} className="border-b px-2.5 py-1.5 text-left font-medium whitespace-nowrap text-muted-foreground">
                      <button
                        className="inline-flex items-center gap-1 hover:text-foreground"
                        onClick={h.column.getToggleSortingHandler()}
                      >
                        <table.FlexRender header={h} />
                        {maskedNames.has(h.column.id) && (
                          <span className="rounded bg-warning/15 px-1 text-[10px] text-warning">masked</span>
                        )}
                        {sorted === "asc" && <ArrowUp className="size-3" />}
                        {sorted === "desc" && <ArrowDown className="size-3" />}
                      </button>
                    </th>
                  );
                })}
              </tr>
            ))}
          </thead>
          <tbody>
            {rowModel.length === 0 ? (
              <tr>
                <td colSpan={columns.length} className="px-3 py-6 text-center text-muted-foreground">
                  {emptyText}
                </td>
              </tr>
            ) : (
              rowModel.map((row) => (
                <tr
                  key={row.id}
                  className={cn("border-b last:border-0 hover:bg-muted/30", onRowClick && "cursor-pointer")}
                  onClick={onRowClick ? () => onRowClick(row.original) : undefined}
                >
                  {row.getAllCells().map((cell) => (
                    <td
                      key={cell.id}
                      className={cn(
                        "max-w-[28rem] truncate px-2.5 font-mono tabular-nums",
                        dense ? "py-1" : "py-2",
                        cell.getValue() == null && "text-muted-foreground/60",
                      )}
                    >
                      <table.FlexRender cell={cell} />
                    </td>
                  ))}
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
      {table.getPageCount() > 1 && (
        <div className="flex items-center justify-end gap-2 text-xs text-muted-foreground">
          <span className="tabular-nums">
            Page {state.pagination.pageIndex + 1} of {table.getPageCount()}
          </span>
          <Button variant="outline" size="icon-xs" aria-label="Previous page" disabled={!table.getCanPreviousPage()} onClick={() => table.previousPage()}>
            <ChevronLeft />
          </Button>
          <Button variant="outline" size="icon-xs" aria-label="Next page" disabled={!table.getCanNextPage()} onClick={() => table.nextPage()}>
            <ChevronRight />
          </Button>
        </div>
      )}
    </div>
  );
}
