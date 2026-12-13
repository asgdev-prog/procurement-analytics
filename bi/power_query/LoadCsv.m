(tableName as text, columns as list) as table =>
let
    // Empty ExportFolder selects the bundled synthetic snapshot.
    Snapshot = if Text.Trim(ExportFolder) = ""
        then Binary.Decompress(Binary.FromText(Record.Field(EmbeddedCsv, tableName), BinaryEncoding.Base64), Compression.Deflate)
        else File.Contents(ExportFolder & "/" & tableName & ".csv"),
    Names = List.Transform(columns, each _{0}),
    Raw = Csv.Document(Snapshot, [
        Delimiter = ",", Columns = List.Count(Names), Encoding = 65001,
        QuoteStyle = QuoteStyle.Csv, ExtraValues = ExtraValues.Error
    ]),
    WithHeaders = Table.PromoteHeaders(Raw, [PromoteAllScalars = true]),
    Checked = if Value.Equals(Table.ColumnNames(WithHeaders), Names)
        then WithHeaders else error Error.Record("ExportSchema", "Unexpected CSV columns", tableName),
    TypeOf = (kind as text) as type =>
        if kind = "whole" then Int64.Type else
        if kind = "number" then type number else
        if kind = "date" then type date else
        if kind = "datetime" then type datetime else
        if kind = "logical" then type logical else type text,
    ReadValue = (value as nullable text, kind as text) as any =>
        if value = null or value = "" then null else
        if kind = "whole" then Int64.From(value, "en-US") else
        if kind = "number" then Number.FromText(value, "en-US") else
        if kind = "date" then Date.FromText(value, [Format = "yyyy-MM-dd", Culture = "en-US"]) else
        if kind = "datetime" then DateTimeZone.RemoveZone(DateTimeZone.SwitchZone(
            DateTimeZone.FromText(value, [Culture = "en-US"]), 0
        )) else
        if kind = "logical" then
            if value = "true" then true else if value = "false" then false else
                error Error.Record("ExportBoolean", "Expected true or false", tableName)
        else value,
    Operations = List.Transform(columns, each
        let Name = _{0}, Kind = _{1}
        in {Name, (value as nullable text) => ReadValue(value, Kind), TypeOf(Kind)}
    )
in
    Table.TransformColumns(Checked, Operations, null, MissingField.Error)
