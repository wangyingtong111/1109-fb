with seed as (select 1)
select * from (
    with use_seed as (select * from seed), seed as (select 2)
    select * from seed
)
