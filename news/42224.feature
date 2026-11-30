Added chronological and lazy alarm occurrence iteration with
:meth:`icalendar.alarms.Alarms.iter_times`. Alarm occurrences now retain their
trigger source and zero-based repeat index, while :attr:`icalendar.alarms.Alarms.times`
remains available as a list in chronological order.
