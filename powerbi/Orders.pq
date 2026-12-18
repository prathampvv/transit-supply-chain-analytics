let
    Source = Csv.Document(File.Contents("C:\Transit\output\orders.csv"),[Delimiter=",", Encoding=65001, QuoteStyle=QuoteStyle.Csv]),
    Headers = Table.PromoteHeaders(Source,[PromoteAllScalars=true]),
    Typed = Table.TransformColumnTypes(Headers,{{"day",type date},{"dispatch",type date},{"remaining",Int64.Type},{"handling",Int64.Type},{"promise",Int64.Type},{"units",Int64.Type},{"value",Currency.Type},{"freight",Currency.Type},{"risk",type number},{"exposure",type number},{"late",Int64.Type},{"review",Int64.Type},{"unusual",Int64.Type},{"sp_rain_mm",type number}},"en-US"),
    Origin = Table.AddColumn(Typed,"Origin",each Text.Start([route],2),type text)
in Origin
