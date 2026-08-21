"""
DevMate — Commerce & Storefront System.

Provides:
- Product catalog & inventory management (/product_add, /product_list, /product_view)
- Storefront discovery & checkout (/purchase)
- Customer order fulfillment & invoice tracking (/orders)
"""

import logging
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

from bot.services.database import db

logger = logging.getLogger("devmate.commerce")

COLOR_STORE = discord.Color.from_rgb(46, 204, 113)  # Emerald green
COLOR_PRIMARY = discord.Color.from_rgb(52, 152, 219)


class PurchaseConfirmView(discord.ui.View):
    """Confirmation view before completing product checkout."""

    def __init__(self, product: dict, customer: discord.User | discord.Member) -> None:
        super().__init__(timeout=60)
        self.product = product
        self.customer = customer

    @discord.ui.button(label="Confirm & Purchase", style=discord.ButtonStyle.success, emoji="💳")
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        """Process order, deliver digital payload via DM, and record in DB."""
        if interaction.user.id != self.customer.id:
            await interaction.response.send_message("❌ This purchase window belongs to another user.", ephemeral=True)
            return

        p = self.product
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
        await interaction.response.edit_message(view=self)

        # Attempt digital payload delivery via DM
        payload = p.get("delivery_payload")
        dm_status = "Delivery payload sent to your Direct Messages!"
        if payload:
            try:
                dm_embed = discord.Embed(
                    title=f"📦 Order Delivery — {p['name']}",
                    description=f"Thank you for your purchase!\n\n**Order ID:** `#{order_id}`\n**Item Delivered:**\n```\n{payload}\n```",
                    color=COLOR_STORE,
                )
                await self.customer.send(embed=dm_embed)
            except discord.Forbidden:
                dm_status = "⚠️ Could not DM your delivery payload (DMs are closed). Please contact a server admin."

        await interaction.followup.send(
            f"🎉 **Payment & Order Completed!**\n**Order:** `#{order_id}`\n**Item:** {p['name']}\n**Amount:** `${p['price']:.2f}`\n\n{dm_status}",
            ephemeral=True,
        )


class Commerce(commands.Cog):
    """Commerce, Storefront, and Order Management."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    # ── 1. Products ──────────────────────────────────────────────────────────
    @app_commands.command(name="product_add", description="Add a new digital item to the server storefront.")
    @app_commands.describe(
        name="Product title",
        price="Price in USD (e.g. 9.99)",
        description="Detailed description of the product",
        stock="Stock quantity (-1 for unlimited)",
        delivery_payload="Secret digital asset, code, or link delivered to buyer DM upon purchase",
    )
    @app_commands.checks.has_permissions(administrator=True)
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

        embed = discord.Embed(
            title=f"🛍️ Product Created — #{pid}",
            description=f"**Item:** {name}\n**Price:** `${price:.2f}`\n**Stock:** {'Unlimited' if stock == -1 else stock}\n**Description:** {description}",
            color=COLOR_STORE,
        )
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="product_list", description="Browse all available products in the server store.")
    async def product_list(self, interaction: discord.Interaction) -> None:
        """Display storefront products catalog."""
        if not interaction.guild:
            return

        products = await db.get_products(interaction.guild.id)
        if not products:
            await interaction.response.send_message("🛍️ The server storefront currently has no active products.", ephemeral=True)
            return

        embed = discord.Embed(
            title=f"🛒 {interaction.guild.name} Storefront Catalog",
            description="Use `/purchase [product_id]` to buy any item listed below.\n",
            color=COLOR_STORE,
        )
        for p in products:
            stock_str = "Unlimited" if p["stock"] == -1 else f"{p['stock']} remaining"
            embed.add_field(
                name=f"📦 ID #{p['id']} — {p['name']} (${p['price']:.2f})",
                value=f"{p['description']}\n*Stock: {stock_str}*",
                inline=False,
            )
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="product_view", description="Inspect detailed info for a specific product.")
    @app_commands.describe(product_id="ID of the product")
    async def product_view(self, interaction: discord.Interaction, product_id: int) -> None:
        """View a single product."""
        p = await db.get_product(product_id)
        if not p or (interaction.guild and p["guild_id"] != interaction.guild.id):
            await interaction.response.send_message("❌ Product not found.", ephemeral=True)
            return

        embed = discord.Embed(
            title=f"🛍️ {p['name']}",
            description=f"**Price:** `${p['price']:.2f}`\n**Stock:** {'Unlimited' if p['stock'] == -1 else p['stock']}\n\n**Description:**\n{p['description']}",
            color=COLOR_STORE,
        )
        embed.set_footer(text=f"Product #{p['id']} • Run /purchase {p['id']} to buy")
        await interaction.response.send_message(embed=embed)

    # ── 2. Checkout ──────────────────────────────────────────────────────────
    @app_commands.command(name="purchase", description="Purchase a product from the server storefront.")
    @app_commands.describe(product_id="ID of the product to purchase")
    async def purchase(self, interaction: discord.Interaction, product_id: int) -> None:
        """Initiate purchase flow."""
        p = await db.get_product(product_id)
        if not p or (interaction.guild and p["guild_id"] != interaction.guild.id):
            await interaction.response.send_message("❌ Product not found.", ephemeral=True)
            return

        embed = discord.Embed(
            title=f"🛒 Checkout — {p['name']}",
            description=(
                f"You are about to purchase **{p['name']}**.\n\n"
                f"• **Price:** `${p['price']:.2f} {p.get('currency', 'USD')}`\n"
                f"• **Description:** {p['description']}\n\n"
                "Click **Confirm & Purchase** below to finalize."
            ),
            color=COLOR_STORE,
        )
        view = PurchaseConfirmView(product=p, customer=interaction.user)
        await interaction.response.send_message(embed=embed, view=view, ephemeral=True)

    # ── 3. Orders ────────────────────────────────────────────────────────────
    @app_commands.command(name="orders", description="Review server customer order history.")
    @app_commands.checks.has_permissions(administrator=True)
    async def orders(self, interaction: discord.Interaction) -> None:
        """View server orders."""
        if not interaction.guild:
            return

        orders_list = await db.fetch_all("SELECT * FROM orders WHERE guild_id = ? ORDER BY id DESC LIMIT 15", (interaction.guild.id,))
        if not orders_list:
            await interaction.response.send_message("ℹ️ No customer orders recorded yet.", ephemeral=True)
            return

        embed = discord.Embed(
            title=f"🧾 Order & Invoice History — {interaction.guild.name}",
            color=COLOR_PRIMARY,
        )
        for o in orders_list:
            embed.add_field(
                name=f"Order #{o['id']} • <@{o['customer_id']}>",
                value=f"**Item:** {o['product_name']}\n**Amount:** `${o['amount']:.2f}`\n**Date:** {o['created_at'][:19]}",
                inline=False,
            )
        await interaction.response.send_message(embed=embed)


async def setup(bot: commands.Bot) -> None:
    """Register Commerce cog."""
    await bot.add_cog(Commerce(bot))
