Feature: Insert a row into a table
  In order to add a new business entry to an existing detail table
  As a developer using python-docx
  I need to insert a row while keeping merged cells and their references intact

  Scenario: Inserted row joins a vertical span, keeping independent items distinct
     Given a detail table whose left column merges Group across two rows and whose right
            column holds independent items A and B
      When I insert a row at index 1 joining the span and set its right cell text to X
      Then the table has 3 rows
       And the Group cell still resolves to its original material in every row
       And the right column cells read A, X, B as three independent cells
       And the original B cell still anchors its comment and keeps its paragraph order

  Scenario: The merged relationship survives saving and reopening
     Given a detail table whose left column merges Group across two rows and whose right
            column holds independent items A and B
       And a separate summary table referencing the original rows
      When I insert a row at index 1 joining the span, set its right cell text to X, and
           save and reopen the document
      Then the reopened detail table has 3 rows
       And the reopened Group cell is one material spanning all three rows
       And the reopened right column cells read A, X, B
       And the summary table still resolves its reference to the original row marker

  Scenario: Inserted row splits the vertical span, rebuilding only the selected region
     Given a detail table whose left column merges Group across two rows and whose right
            column holds independent items A and B
      When I insert a row at index 1 splitting the span
      Then the original Group cell keeps its content and covers only the first row
       And the inserted left cell is a fresh span root
       And the original continuation cell now continues the fresh root
       And the right column cells remain independent

  Scenario: A combined horizontal and vertical span is reported with coordinates
     Given a table with a cell spanning two rows and two columns
      When I insert a row at index 1 without choosing how to treat the span
      Then an AmbiguousInsertionError is raised naming the cell grid coordinates

  Scenario: A row can still be appended at the end of the table
     Given a table with two rows and two columns
      When I insert a row at index equal to the row count
      Then the table has 3 rows
       And the new row has 2 cells
