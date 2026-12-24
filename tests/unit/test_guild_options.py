from app.modules.wow.guild_options import GuildOption, guild_options
from app.modules.wow.schemas import GuildRead, RaidProgressEntryRead
from tests.web.helpers import guild, progress_row


def test_guilds_with_progress_come_first_and_one_name_is_one_option() -> None:
    guilds = [
        GuildRead.model_validate(row)
        for row in (
            guild("beta"),
            guild("Twin", "tarren-mill"),
            guild("Alpha"),
            guild("Twin", "howling-fjord"),
            guild("Top"),
        )
    ]
    ranking = [
        RaidProgressEntryRead.model_validate(row)
        for row in (
            progress_row(guild_name="Top", difficulty="mythic", bosses_killed=2),
            progress_row(guild_name="Twin", bosses_killed=5),
            progress_row(guild_name="Twin", realm_slug="howling-fjord", bosses_killed=1),
        )
    ]

    assert guild_options(guilds, ranking) == [
        GuildOption("Top", ("Tarren Mill EU",), "2/9 M"),
        GuildOption("Twin", ("Howling Fjord EU", "Tarren Mill EU"), "5/9 H"),
        GuildOption("Alpha", ("Tarren Mill EU",), None),
        GuildOption("beta", ("Tarren Mill EU",), None),
    ]
