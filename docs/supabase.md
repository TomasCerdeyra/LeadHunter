**English** • [Español](es/supabase.md)

← [Back to README](../README.md)

# The cloud database (Supabase, optional)

**You don't need it to use LeadHunter.** By default everything is saved in a local file, `leadhunter.db`, without creating any account.

Use a cloud database if you want your data not to depend on a single computer. LeadHunter works with any **PostgreSQL** database, and the simplest way to get one for free is [Supabase](https://supabase.com).

## Step by step

### 1. Create the project

1. Go to [supabase.com](https://supabase.com) and create an account (you can use your GitHub one).
2. Click **New project**.
3. Pick a name, a **database password** (save it, you'll need it) and the closest region (for Argentina, **South America (São Paulo)**).
4. Click **Create new project** and wait a couple of minutes for it to finish.

### 2. Copy the connection string

1. At the top, click **Connect**.
2. Choose the **Connection string** tab and the **Session pooler** option.
3. Copy the address. It looks like this:

```
postgresql://postgres.abcd1234:[YOUR-PASSWORD]@aws-0-sa-east-1.pooler.supabase.com:5432/postgres
```

4. Replace `[YOUR-PASSWORD]` (brackets included) with the password you chose in step 1.

> Use the **Session pooler** one, not the "Direct connection": the direct one doesn't work on many home networks.

### 3. Put it in LeadHunter

In your `.env` file:

```ini
DATABASE_URL=postgresql://postgres.abcd1234:tu-contraseña@aws-0-sa-east-1.pooler.supabase.com:5432/postgres
```

No need to create tables by hand: LeadHunter creates them by itself the first time it starts.

## Good to know about the free plan

- **500 MB of space.** Enough for tens of thousands of businesses. LeadHunter stops new sweeps at 90% so it doesn't fill up. The `uv run leadhunter salud` command tells you how much it takes up.
- **It pauses after a week without use.** If the database stops answering, go to Supabase, open the project and click **Restore**. No data is lost.
- **Freeing up space:** the database is yours and you manage it, from the Supabase dashboard. Keep in mind what the [legal notice](aviso-legal.md) says about how long Google data can be kept.

## Another PostgreSQL database?

It works with any PostgreSQL. Put its address in `DATABASE_URL` in the format `postgresql://user:password@host:port/database`.

---

← [Back to README](../README.md)
