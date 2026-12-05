with recursive seed as (
    select 1 as x
    union all
    select x + 1 from seed where x < 5
)
select * from seed
