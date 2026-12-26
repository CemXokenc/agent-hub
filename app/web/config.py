"""Settings of the website. It is a client of the REST API: no database settings here."""

from pydantic import Field

from app.clients.config import BaseClientSettings


class WebSettings(BaseClientSettings):
    # The public address of the site without the scheme (agent-hub.duckdns.org). Empty: the site
    # does not know its address (local run), so it writes no absolute links.
    site_host: str = Field(default="", validation_alias="SITE_HOST")

    # The address of the assistant service (app.orchestrator). Empty: the site has no login and
    # no chat.
    orchestrator_url: str = Field(default="", validation_alias="ORCHESTRATOR_URL")

    @property
    def site_url(self) -> str:
        return f"https://{self.site_host}" if self.site_host else ""
