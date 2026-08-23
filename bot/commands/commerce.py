"""
DevMate — Commerce & Storefront System.

Provides:
- Product catalog & inventory management (/product_add, /product_edit,
  /product_delete, /product_list, /product_view)
- Storefront discovery & one-click checkout (/purchase + Buy buttons)
- Automatic stock decrementing and out-of-stock protection
- Customer order fulfillment & invoice tracking (/orders)
"""

import logging
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

from bot.services.database import db
from bot.utils import ui_kit

logger = logging.getLogger("devmate.commerce")


class PurchaseConfirmView(discord.ui.View):
    """Confirmation view before completing product checkout."""

    def __init__(self, product: dict, customer: discord.User | discord.Member) -> None:
        super().__init__(timeout=60)
        self.product = product
        self.customer = customer

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.customer.id:
            await interaction.response.send_message("🔒 This checkout belongs to another user.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Confirm Purchase", style=discord.ButtonStyle.success, emoji="💳")
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        """Process order, reserve stock, deliver payload via DM, record in DB."""
        p = self.product

        ok = await db.decrement_stock(p["id"])
        if not ok:
            await interaction.response.edit_message(
                embed=ui_kit.error_embed("Out of Stock", f"**{p['name']}** just sold out — sorry!"),
                view=None,
            )
            return

        order_id = await db.record_order(
            guild_id=p["guild_id"],
            customer_id=self.customer.id,
            product_id=p["id"],
            product_name=p["name"],
            amount=p["price"],
            currency=p.get("currency", "USD"),
        )

        button.disabled = True
        button.label = "Purchased ✅"
        self.cancel_button.disabled = True
        await interaction.response.edit_message(view=self)

        # Attempt digital payload delivery via DM
        payload = p.get("delivery_payload")
        dm_status = "📬 Delivery details are in your DMs!" if payload else "ℹ️ No digital delivery attached to this item."
        if payload:
            try:
                dm_embed = ui_kit.success_embed(
                    f"Order Delivered — {p['name']}",
                    f"**Order:** `#{order_id}`\n\n**Your item:**\n```\n{payload}\n```",
                )
                await self.customer.send(embed=dm_embed)
            except discord.Forbidden:
                dm_status = "⚠️ Couldn't DM your item (DMs closed) — contact a server admin."

        await interaction.followup.send(
            embed=ui_kit.success_embed(
                "Order Complete",
                f"**Order:** `#{order_id}`\n**Item:** {p['name']}\n"
                f"**Amount:** `${p['price']:.2f} {p.get('currency', 'USD')}`\n\n{dm_status}",
            ),
            ephemeral=True,
        )

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary, emoji="❌")
    async def cancel_button(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await interaction.response.edit_message(
            embed=ui_kit.info_embed("Checkout Cancelled", "No charge was made."),
            view=None,
        )


class BuyNowView(discord.ui.View):
    """One-click purchase launcher attached to product listings."""

    def __init__(self, product_id: int, author: discord.abc.User) -> None:
        super().__init__(timeout=120)
        self.product_id = product_id
        self.author = author

    @discord.ui.button(label="Buy Now", style=discord.ButtonStyle.success, emoji="🛒")
    async def buy(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        cog: Commerce = interaction.client.get_cog("Commerce")  # type: ignore[assignment]
        if cog is None:
            await interaction.response.send_message(
                embed=ui_kit.error_embed("Store Unavailable"), ephemeral=True
            )
            return
        await cog.run_checkout(interaction, self.product_id)


class Commerce(commands.Cog):
    """Commerce, Storefront, and Order Management."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    # ── Shared checkout flow ────────────────────────────────────────────────
    async def run_checkout(self, interaction: discord.Interaction, product_id: int) -> None:
        """Validate product/stock and present the confirmation card."""
        p = await db.get_product(product_id)
        if not p or (interaction.guild and p["guild_id"] != interaction.guild.id):
            await interaction.response.send_message(
                embed=ui_kit.error_embed("Product Not Found", "That item doesn't exist in this store."),
                ephemeral=True,
            )
            return

        if p["stock"] == 0:
            await interaction.response.send_message(
                embed=ui_kit.error_embed("Out of Stock", f"**{p['name']}** has sold out."),
                ephemeral=True,
            )
            return

        e = ui_kit.info_embed(
            f"🛒 Checkout — {p['name']}",
            (
                f"You're buying **{p['name']}**.\n\n"
                f"• **Price:** `${p['price']:.2f} {p.get('currency', 'USD')}`\n"
                f"• **Stock left:** {'Unlimited' if p['stock'] == -1 else p['stock']}\n\n"
                f"{p['description']}"
            ),
        )
        view = PurchaseConfirmView(product=p, customer=interaction.user)
        await interaction.response.send_message(embed=e, view=view, ephemeral=True)

    # ── 1. Products ──────────────────────────────────────────────────────────
    @app_commands.command(name="product_add", description="Add a new digital item to the server storefront.")
    @app_commands.describe(
        name="Product title",
        price="Price in USD (e.g. 9.99)",
        description="Detailed description of the product",
        stock="Stock quantity (-1 for unlimited)",
        delivery_payload="Secret digital asset delivered to buyer DM upon purchase",
    )
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.guild_only()
    async def product_add(
        self,
        interaction: discord.Interaction,
        name: str,
        price: float,
        description: str,
        stock: Optional[int] = -1,
        delivery_payload: Optional[str] = None,
    ) -> None:
        """Create a new storefront product."""
        if not interaction.guild:
            return

        pid = await db.add_product(
            guild_id=interaction.guild.id,
            name=name,
            description=description,
            price=price,
            stock=stock if stock is not None else -1,
            delivery_payload=delivery_payload,
        )

        e = ui_kit.success_embed(
            f"Product Created — #{pid}",
            f"**Item:** {name}\n**Price:** `${price:.2f}`\n"
            f"**Stock:** {'Unlimited' if stock == -1 else stock}\n**Description:** {description}",
            guild=interaction.guild,
        )
        await interaction.response.send_message(embed=e)

    @app_commands.command(name="product_edit", description="Update an existing storefront product.")
    @app_commands.describe(
        product_id="ID of the product to edit",
        name="New title",
        price="New price in USD",
        description="New description",
        stock="New stock (-1 for unlimited)",
    )
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.guild_only()
    async def product_edit(
        self,
        interaction: discord.Interaction,
        product_id: int,
        name: Optional[str] = None,
        price: Optional[float] = None,
        description: Optional[str] = None,
        stock: Optional[int] = None,
    ) -> None:
        """Patch any subset of product fields."""
        if not interaction.guild:
            return

        existing = await db.get_product(product_id)
        if not existing or existing["guild_id"] != interaction.guild.id:
            await interaction.response.send_message(
                embed=ui_kit.error_embed("Product Not Found"), ephemeral=True
            )
            return

        new_name = name if name is not None else existing["name"]
        new_price = price if price is not None else existing["price"]
        new_desc = description if description is not None else existing["description"]
        new_stock = stock if stock is not None else existing["stock"]

        await db.execute(
            "UPDATE products SET name = ?, price = ?, description = ?, stock = ? WHERE id = ?",
            (new_name, new_price, new_desc, new_stock, product_id),
        )
        await interaction.response.send_message(
            embed=ui_kit.success_embed(
                f"Product #{product_id} Updated",
                f"**Item:** {new_name}\n**Price:** `${new_price:.2f}`\n"
                f"**Stock:** {'Unlimited' if new_stock == -1 else new_stock}",
                guild=interaction.guild,
            )
        )

    @app_commands.command(name="product_delete", description="Remove a product from the storefront.")
    @app_commands.describe(product_id="ID of the product to remove")
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.guild_only()
    async def product_delete(self, interaction: discord.Interaction, product_id: int) -> None:
        """Delete a product after confirmation."""
        if not interaction.guild:
            return

        existing = await db.get_product(product_id)
        if not existing or existing["guild_id"] != interaction.guild.id:
            await interaction.response.send_message(
                embed=ui_kit.error_embed("Product Not Found"), ephemeral=True
            )
            return

        e = ui_kit.warning_embed(
            f"Delete {existing['name']}?",
            f"This permanently removes **{existing['name']}** (`#{product_id}`) from the store.",
        )
        from bot.utils.views import ConfirmView

        view = ConfirmView(interaction.user)
        await interaction.response.send_message(embed=e, view=view, ephemeral=True)
        await view.wait()
        if view.confirmed:
            await db.delete_product(interaction.guild.id, product_id)
            await interaction.followup.send(
                embed=ui_kit.success_embed(f"Deleted #{product_id}", f"**{existing['name']}** removed from the store."),
                ephemeral=True,
            )

    @app_commands.command(name="product_list", description="Browse all available products in the server store.")
    @app_commands.guild_only()
    async def product_list(self, interaction: discord.Interaction) -> None:
        """Display storefront products catalog."""
        if not interaction.guild:
            return

        products = await db.get_products(interaction.guild.id)
        if not products:
            await interaction.response.send_message(
                embed=ui_kit.info_embed(
                    "🛍️ Empty Storefront",
                    "Nothing is listed yet.\nAdmins can add items with **/product_add**.",
                ),
                ephemeral=True,
            )
            return

        base = ui_kit.info_embed(
            f"🛒 {interaction.guild.name} Storefront",
            "*Click **Buy Now** under an item to check out instantly.*",
            guild=interaction.guild,
        )

        fields = []
        for p in products:
            stock_str = "♾️ Unlimited" if p["stock"] == -1 else ("🔴 Sold out" if p["stock"] == 0 else f"📦 {p['stock']} left")
            fields.append(
                (
                    f"📦 #{p['id']} • {p['name']} — ${p['price']:.2f}",
                    f"{p['description'][:150]}\n*{stock_str}*",
                    False,
                )
            )

        from bot.utils.views import Paginator, paginate_fields

        pages = paginate_fields(base, fields, per_page=6, footer_suffix="/purchase <id> also works")
        view = Paginator(pages, user=interaction.user)
        await interaction.response.send_message(embed=pages[0], view=view)

    @app_commands.command(name="product_view", description="Inspect detailed info for a specific product.")
    @app_commands.describe(product_id="ID of the product")
    @app_commands.guild_only()
    async def product_view(self, interaction: discord.Interaction, product_id: int) -> None:
        """View a single product with a Buy Now shortcut."""
        p = await db.get_product(product_id)
        if not p or (interaction.guild and p["guild_id"] != interaction.guild.id):
            await interaction.response.send_message(
                embed=ui_kit.error_embed("Product Not Found"), ephemeral=True
            )
            return

        stock_str = "♾️ Unlimited" if p["stock"] == -1 else ("🔴 Sold out" if p["stock"] == 0 else f"📦 {p['stock']}")
        e = ui_kit.info_embed(
            f"🛍️ {p['name']}",
            f"**Price:** `${p['price']:.2f} {p.get('currency', 'USD')}`\n"
            f"**Stock:** {stock_str}\n\n**Description:**\n{p['description']}",
            guild=interaction.guild,
        )
        ui_kit.brand_footer(e, interaction.guild, text=f"Product #{p['id']}")
        view = BuyNowView(p["id"], interaction.user) if p["stock"] != 0 else None
        await interaction.response.send_message(embed=e, view=view)

    # ── 2. Checkout ──────────────────────────────────────────────────────────
    @app_commands.command(name="purchase", description="Purchase a product from the server storefront.")
    @app_commands.describe(product_id="ID of the product to purchase")
    @app_commands.guild_only()
    async def purchase(self, interaction: discord.Interaction, product_id: int) -> None:
        """Initiate the private checkout flow."""
        await self.run_checkout(interaction, product_id)

    # ── 3. Orders ────────────────────────────────────────────────────────────
    @app_commands.command(name="orders", description="Review server customer order history.")
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.guild_only()
    async def orders(self, interaction: discord.Interaction) -> None:
        """View server orders."""
        if not interaction.guild:
            return

        rows = await db.fetch_all(
            "SELECT * FROM orders WHERE guild_id = ? ORDER BY id DESC LIMIT 45",
            (interaction.guild.id,),
        )
        if not rows:
            await interaction.response.send_message(
                embed=ui_kit.info_embed("🧾 No Orders Yet", "Customer purchases will appear here."),
                ephemeral=True,
            )
            return

        revenue = sum(o["amount"] for o in rows)
        base = ui_kit.info_embed(
            f"🧾 Order History — {interaction.guild.name}",
            f"Latest {len(rows)} orders • Revenue shown: **${revenue:.2f}**",
            guild=interaction.guild,
        )
        fields = [
            (
                f"Order #{o['id']} • <@{o['customer_id']}>",
                f"**Item:** {o['product_name']}\n**Amount:** ${o['amount']:.2f}\n**Date:** {o['created_at'][:19]}",
                False,
            )
            for o in rows
        ]

        from bot.utils.views import Paginator, paginate_fields

        pages = paginate_fields(base, fields, per_page=8)
        view = Paginator(pages, user=interaction.user)
        await interaction.response.send_message(embed=pages[0], view=view)


async def setup(bot: commands.Bot) -> None:
    """Register Commerce cog."""
    await bot.add_cog(Commerce(bot))
