# Downstream: other places that follow this calendar

The calendar is the one place an event is written. `publish.yml` compiles the static feeds (`feeds/events.json`,
`feeds/rss.xml`, `calendar.ics`) and fires **one** webhook when the set of events changes. Everything below reads
those, on the receiving side. No integration with any of these services runs inside GitHub Actions, and no service
needs a key to this repository.

Throughout, `https://<org>.github.io/calendar/` is the calendar's address. The feed's fields: [`FEEDS.md`](FEEDS.md).

## WordPress

Use a lightweight WPCode snippet or an RSS or JSON importer plugin to fetch the feed and create event posts.

- **What the WordPress side sets up:** a plugin that imports from a feed on a schedule (an RSS importer reads
  `feeds/rss.xml`; a JSON or "custom feed" importer reads `feeds/events.json` and maps its fields), or a small
  WPCode PHP snippet that fetches `feeds/events.json` with `wp_remote_get` on a `wp_cron` schedule and creates or
  updates a post per `uid`.
- **What to map:** `title` → post title; `summary` and `body_html` → content; `next[0].start` → the event's date
  (convert from UTC to the site's zone); `ticketing_url` → the registration button; `flyer` → featured image (the
  plugin downloads it); `url` → "more". Key the posts on `uid`, so an update changes the post and never doubles it.
- **Honest limits:** WordPress fetches on its own schedule (WP-Cron runs when someone visits the site). Event
  plugins differ in what they import; check that yours keeps a repeating meeting as one post with its rule, or
  decide to import only `next[0]`. PIR's WordPress already runs The Events Calendar, which can subscribe to an
  `.ics` itself (its "iCal importer" add-on): `calendar.ics` works there too.

## Discord and Telegram

Point a webhook or bot script at `events.json` on push to post formatted announcements, with the flyer from
`/assets/` and a one-click `.ics` link.

- **Discord, the simplest way:** a channel webhook (Server Settings → Integrations → Webhooks) gives an address to
  POST to. Discord accepts its own message shape (`content`, `embeds`), not this calendar's payload, so something
  in between turns one into the other: an n8n or Make scenario (below), or a few lines on any small server. Each
  added event becomes an embed: the title, `summary`, the next date, `flyer` as the image, and `ics` and
  `ticketing_url` as links.
- **Telegram:** a bot (made with BotFather, Telegram's own bot for making bots) posts with the Bot API's `sendMessage` or `sendPhoto` to a channel or
  group the bot is an admin of. The same in-between step formats the text and sends the flyer.
- **Honest limits:** the webhook address and the bot's token are the receiving side's secrets. Keep them in n8n,
  Make or the bot's own host, never in this repository. If the in-between step is down when a change is pushed,
  that one announcement is missed; `events.json` still has everything, so a scheduled run can catch up.

## Social media (Facebook, Instagram, X) and Signal

Connect `feeds/rss.xml`, or the single webhook payload from GitHub Actions, into n8n or Make (free tiers handle
webhook-to-social routing) to distribute the copy and the flyer.

- **The way in:** in n8n, a *Webhook* trigger node gives the address to save as this repository's
  `CALENDAR_WEBHOOK_URL`; or an *RSS Feed Read* trigger polls `feeds/rss.xml`. In Make, a *Custom webhook* or the
  *RSS* module does the same.
- **The way out:** each network needs its own connection made by the person who owns that account: Facebook Pages
  and Instagram through Meta's Graph API (an Instagram professional account linked to a Facebook Page; Instagram
  needs an image, so the event needs a `flyer`), X through its API under the plan the account holds.
- **Signal** has no official API for bots or channels. Posting there automatically means running an unofficial
  bridge (such as signal-cli) on a number the community owns, which is a choice to make with care. The plain way is a
  person sharing the event's page (`url`) by hand.
- **Honest limits:** free tiers cap how many runs or operations a month they allow, and the social networks change
  their API rules and prices. Check each one's current terms before relying on it.

## Zeffy

Include a `ticketing_url` in the event's front matter. When you create the campaign in Zeffy, paste its link into
the event file, and it reaches the `.ics` description, this site, WordPress and the social posts with the rest.

- **What to paste:** the public page of the Zeffy ticketing or donation form (`https://www.zeffy.com/…`), as Zeffy
  shows it to share. Nothing else from Zeffy goes in the file.
- **Honest limits:** the calendar does not read Zeffy, so a sold-out or closed form is not reflected until someone
  changes the event (set `status: cancelled`, or remove the `ticketing_url`). Zeffy is free for nonprofits; what it
  asks of the buyer (its optional contribution) is Zeffy's own page's business.

## The webhook itself

- **Set it up:** in the repository on GitHub, Settings → Secrets and variables → Actions → *New repository secret*,
  named `CALENDAR_WEBHOOK_URL`, holding the address n8n, Make or your own server gave you. Absent, no call is made.
- **When it fires:** only on a push to `main` that changes the set of events: one added, removed, or changed in
  anything a reader sees (compared with the copy of `events.json` that was live before the push). Not on the weekly
  rebuild, not on a change to the look.
- **What it sends:** one POST of the payload in [`FEEDS.md`](FEEDS.md#the-webhooks-payload). It is sent once and not
  retried; a receiver that needs certainty also reads `events.json`.
