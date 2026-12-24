'''
csvexport writes the tables of the data database to CSV files, byte for byte as pandas'
to_csv() did in earlier versions: the scripts that read these files must not see a change.
Loading pandas only for this took a few seconds each time SEBASTES was closed.
'''

import csv


def writeQuery(connection, sql, filename, headers={}):
    '''
    writeQuery writes the rows of a query. headers maps the column names to change.
    '''
    cursor = connection.execute(sql)
    names = [headers.get(column[0], column[0]) for column in cursor.description]
    columns = [writtenColumn(column) for column in zip(*cursor.fetchall())]
    with open(filename, 'w', newline='', encoding='utf-8') as f:
        writer = csv.writer(f)
        writer.writerow(names)
        writer.writerows(zip(*columns))


def writtenColumn(values):
    '''
    writtenColumn returns a column as it goes in the file. Whole numbers get a decimal (12.0) when
    the column also holds decimal numbers or empty cells, because pandas read it as decimal numbers.
    '''
    kinds = {type(value) for value in values}
    if int in kinds and len(kinds) > 1 and kinds <= {int, float, type(None)}:
        return [value if value is None else float(value) for value in values]
    return values
