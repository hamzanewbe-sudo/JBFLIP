import disnake
from disnake.ext import commands
import json
import asyncio
import os
import random
import logging

# --- Configuration & Initialization ---

DATA_FILE = 'data.json'
# !!! IMPORTANT: REPLACE THESE PLACEHOLDER IDs !!!

# 1. Your Discord User ID (for admin commands like /addpet)
OWNER_ID = 1252739450249678931 

# 2. ID of the channel where /deposit and /withdraw tickets are sent
# Action: Replace '0' with the ID of your dedicated ticket channel.
NOTIFY_CHANNEL_ID = 0 

# 3. ID of the channel where /coinflip matches are created
# Action: Replace '0' with the ID of your coin flip match channel.
COIN_FLIP_CHANNEL_ID = 0 


# Bot Setup
intents = disnake.Intents.default()
# Enable logging for disnake/Discord errors
logging.basicConfig(level=logging.INFO)
bot = commands.Bot(command_prefix="!", intents=intents)

# --- Utility Functions for JSON Persistence ---

def load_data():
    """Reads all bot data from the local JSON file."""
    if not os.path.exists(DATA_FILE):
        print(f"ERROR: {DATA_FILE} not found! Creating default structure.")
        # Create a default structure if the file is missing
        default_data = {
          "item_registry": {
            "Torpedo": {"value": 1500000, "taxable": True},
            "Volt Bike": {"value": 80000, "taxable": False},
            "Donut": {"value": 1000, "taxable": True}
          },
          "user_inventories": {},
          "coin_flips": {}
        }
        with open(DATA_FILE, 'w') as f:
            json.dump(default_data, f, indent=2)
        return default_data
        
    with open(DATA_FILE, 'r') as f:
        try:
            return json.load(f)
        except json.JSONDecodeError:
            print("ERROR: data.json is corrupted or empty. Returning empty dataset.")
            return {"item_registry": {}, "user_inventories": {}, "coin_flips": {}}

def save_data(data):
    """Writes all bot data back to the local JSON file."""
    # Note: This operation can be slow or lead to corruption on crash.
    with open(DATA_FILE, 'w') as f:
        json.dump(data, f, indent=2)

def get_user_inventory(user_id: int, data: dict):
    """Fetches user inventory or creates a new one if not found."""
    user_id_str = str(user_id)
    if user_id_str not in data['user_inventories']:
        # Default empty inventory structure
        data['user_inventories'][user_id_str] = {
            'items': {},
            'total_value': 0
        }
    return data['user_inventories'][user_id_str]

# --- Owner/Admin Commands (Item Management) ---

def is_owner():
    """Custom check to ensure only the bot owner can use the command."""
    return commands.check(lambda inter: inter.author.id == OWNER_ID)

@bot.slash_command(name="addpet", description="[OWNER] Adds a new Jailbreak item/pet to the permanent registry.")
@is_owner()
async def add_item(inter: disnake.ApplicationCommandInteraction, name: str, value: int, taxable: bool = True):
    """Adds a new permanent item/pet with a set value."""
    await inter.response.defer(ephemeral=True)
    item_name = name.capitalize()
    
    try:
        data = load_data()
        data['item_registry'][item_name] = {
            'value': value,
            'taxable': taxable
        }
        save_data(data)
        
        await inter.edit_original_response(
            f"✅ **{item_name}** added to the registry with a value of **{value:,}** and is {'taxable' if taxable else 'non-taxable'}."
        )
    except Exception as e:
        print(f"Error adding item: {e}")
        await inter.edit_original_response(f"❌ An error occurred while adding the item: {e}")

@bot.slash_command(name="updatevalue", description="[OWNER] Updates the value of an existing Jailbreak item.")
@is_owner()
async def update_item_value(inter: disnake.ApplicationCommandInteraction, item_name: str, new_value: int):
    """Updates the value of an existing item in the registry."""
    await inter.response.defer(ephemeral=True)
    item_name = item_name.capitalize()
    
    data = load_data()
    if item_name not in data['item_registry']:
        return await inter.edit_original_response(f"❌ Item **{item_name}** not found in the registry.")
        
    try:
        data['item_registry'][item_name]['value'] = new_value
        save_data(data)
        await inter.edit_original_response(
            f"✅ Value of **{item_name}** successfully updated to **{new_value:,}**."
        )
    except Exception as e:
        print(f"Error updating item value: {e}")
        await inter.edit_original_response(f"❌ An error occurred while updating the value: {e}")

@bot.slash_command(name="removeitem", description="[OWNER] Permanently removes an item from the registry and all inventories.")
@is_owner()
async def remove_item(inter: disnake.ApplicationCommandInteraction, item_name: str):
    """Removes an item from the registry and handles its deletion from all user inventories."""
    await inter.response.defer(ephemeral=True)
    item_name = item_name.capitalize()
    
    data = load_data()
    if item_name not in data['item_registry']:
        return await inter.edit_original_original_response(f"❌ Item **{item_name}** not found in the registry.")

    try:
        # 1. Remove from registry
        del data['item_registry'][item_name]
        
        # 2. Remove from all user inventories and update total value
        for user_id, inv in data['user_inventories'].items():
            if item_name in inv['items']:
                inv['items'].pop(item_name)
                # Recalculate total value 
                new_total_value = sum(
                    data['item_registry'].get(name, {'value': 0})['value'] * count
                    for name, count in inv['items'].items()
                )
                inv['total_value'] = new_total_value

        save_data(data)

        await inter.edit_original_response(
            f"🗑️ Item **{item_name}** was permanently removed from the registry and all player inventories."
        )

    except Exception as e:
        print(f"Error removing item: {e}")
        await inter.edit_original_response(f"❌ An error occurred during item removal: {e}")

# --- User Commands (Deposit/Withdrawal - Ticket System) ---

@bot.slash_command(name="deposit", description="Opens a ticket to deposit Jailbreak items into your bot inventory.")
async def deposit_command(inter: disnake.ApplicationCommandInteraction, item_name: str, quantity: int = 1):
    """Initiates the deposit process by creating a notification ticket."""
    
    if NOTIFY_CHANNEL_ID == 0:
        return await inter.response.send_message("❌ The owner has not configured the notification channel ID.", ephemeral=True)

    await inter.response.defer(ephemeral=True)

    notify_channel = bot.get_channel(NOTIFY_CHANNEL_ID)
    if not notify_channel:
        return await inter.edit_original_response("❌ Could not find the Deposit/Withdrawal channel. Check NOTIFY_CHANNEL_ID.")
        
    embed = disnake.Embed(
        title="💸 NEW ITEM DEPOSIT REQUEST",
        description=f"User: {inter.author.mention} (`{inter.author.id}`)\n",
        color=disnake.Color.green()
    )
    embed.add_field(name="Item(s) Requested to Deposit", value=f"**{quantity}x {item_name.capitalize()}**\n\n**Action Required:** Owner must receive the item in Jailbreak and then use the `/notifydeposit` command to update the user's bot inventory.", inline=False)
    
    await notify_channel.send(content=f"<@{OWNER_ID}>", embed=embed)
    
    await inter.edit_original_response(
        f"✅ Deposit ticket created! The owner has been notified. Please be ready to trade **{quantity}x {item_name.capitalize()}** in Jailbreak."
    )

@bot.slash_command(name="notifydeposit", description="[OWNER] Finalize a deposit and update a user's inventory.")
@is_owner()
async def notify_deposit(inter: disnake.ApplicationCommandInteraction, user: disnake.User, item_name: str, quantity: int):
    """Owner command to finalize a deposit and update user inventory."""
    await inter.response.defer(ephemeral=True)
    item_name = item_name.capitalize()
    
    data = load_data()
    item_data = data['item_registry'].get(item_name)

    if not item_data:
        return await inter.edit_original_response(f"❌ Item **{item_name}** does not exist in the official registry. Add it first with `/addpet`.")

    user_inventory = get_user_inventory(user.id, data)
    current_quantity = user_inventory['items'].get(item_name, 0)
    new_quantity = current_quantity + quantity
    
    new_item_value = item_data['value'] * quantity
    
    user_inventory['items'][item_name] = new_quantity
    user_inventory['total_value'] += new_item_value 

    save_data(data)

    await inter.edit_original_response(
        f"✅ Deposit finalized: **{quantity}x {item_name}** added to {user.mention}'s inventory. New {item_name} total: {new_quantity}. User's new total value: {user_inventory['total_value']:,}."
    )


@bot.slash_command(name="withdraw", description="Opens a ticket to withdraw items from your bot inventory.")
async def withdraw_command(inter: disnake.ApplicationCommandInteraction, item_name: str, quantity: int = 1):
    """Initiates the withdrawal process by checking inventory and creating a notification ticket."""
    await inter.response.defer(ephemeral=True)
    
    if NOTIFY_CHANNEL_ID == 0:
        return await inter.edit_original_response("❌ The owner has not configured the notification channel ID.")

    item_name = item_name.capitalize()
    data = load_data()
    user_inventory = get_user_inventory(inter.author.id, data)
    
    if user_inventory['items'].get(item_name, 0) < quantity:
        return await inter.edit_original_response(f"❌ You only have **{user_inventory['items'].get(item_name, 0)}x {item_name}** in your inventory.")

    notify_channel = bot.get_channel(NOTIFY_CHANNEL_ID)
    if not notify_channel:
        return await inter.edit_original_response("❌ Could not find the Deposit/Withdrawal channel. Check NOTIFY_CHANNEL_ID.")
        
    embed = disnake.Embed(
        title="📤 NEW ITEM WITHDRAW REQUEST",
        description=f"User: {inter.author.mention} (`{inter.author.id}`)\n",
        color=disnake.Color.red()
    )
    embed.add_field(name="Item(s) Requested to Withdraw", value=f"**{quantity}x {item_name}**\n\n**Action Required:** Owner must trade the item in Jailbreak and then use the `/notifywithdraw` command to update the user's bot inventory.", inline=False)
    
    await notify_channel.send(content=f"<@{OWNER_ID}>", embed=embed)
    
    await inter.edit_original_response(
        f"✅ Withdrawal ticket created! The owner has been notified. You are withdrawing **{quantity}x {item_name}**."
    )

@bot.slash_command(name="notifywithdraw", description="[OWNER] Finalize a withdrawal and update a user's inventory.")
@is_owner()
async def notify_withdraw(inter: disnake.ApplicationCommandInteraction, user: disnake.User, item_name: str, quantity: int):
    """Owner command to finalize a withdrawal and update user inventory."""
    await inter.response.defer(ephemeral=True)
    item_name = item_name.capitalize()

    data = load_data()
    item_data = data['item_registry'].get(item_name)
    if not item_data:
        return await inter.edit_original_response(f"❌ Item **{item_name}** does not exist in the official registry.")

    user_inventory = get_user_inventory(user.id, data)
    current_quantity = user_inventory['items'].get(item_name, 0)
    
    if current_quantity < quantity:
        return await inter.edit_original_response(f"❌ User **{user.mention}** only has **{current_quantity}x {item_name}** in their inventory, not enough to withdraw.")

    new_quantity = current_quantity - quantity
    new_item_value = item_data['value'] * quantity
    
    if new_quantity > 0:
        user_inventory['items'][item_name] = new_quantity
    else:
        del user_inventory['items'][item_name]
    
    user_inventory['total_value'] -= new_item_value 

    save_data(data)

    await inter.edit_original_response(
        f"✅ Withdrawal finalized: **{quantity}x {item_name}** removed from {user.mention}'s inventory. New {item_name} total: {new_quantity}. User's new total value: {user_inventory['total_value']:,}."
    )


# --- Coinflip Components (UI and Logic) ---

class ItemSelect(disnake.ui.Select):
    """A Select Menu for users to choose their item for the coinflip."""
    def __init__(self, user_items: dict, item_registry: dict):
        options = []
        for item, count in user_items.items():
            if count > 0 and item in item_registry:
                item_value = item_registry[item]['value']
                options.append(disnake.SelectOption(
                    label=f"{item} ({count}x)",
                    value=item,
                    description=f"Value: {item_value:,} | Quantity: {count}"
                ))
        
        super().__init__(
            placeholder="Select the item you want to flip:",
            options=options[:25], 
            min_values=1,
            max_values=1,
            custom_id="coinflip_item_select"
        )
        self._user_items = user_items

class CoinflipView(disnake.ui.View):
    """The main view for initiating and managing a coinflip match."""
    def __init__(self, user_id: int, user_inventory: dict, item_registry: dict, *args, **kwargs):
        super().__init__(*args, **kwargs, timeout=300)
        self.creator_id = user_id
        self.creator_inventory = user_inventory
        self.item_registry = item_registry
        self.selected_item = None
        self.selected_quantity = 1
        self.selected_value = 0
        
        self.add_item(ItemSelect(user_inventory['items'], item_registry))

    @disnake.ui.button(label="1. Confirm Item & Quantity", style=disnake.ButtonStyle.primary, custom_id="confirm_item")
    async def confirm_item(self, button: disnake.ui.Button, inter: disnake.MessageInteraction):
        if inter.author.id != self.creator_id:
            return await inter.response.send_message("This is not your coinflip. Create your own!", ephemeral=True)
            
        select_menu = disnake.utils.get(self.children, custom_id="coinflip_item_select")
        if not select_menu or not select_menu.values:
            return await inter.response.send_message("Please select an item first from the dropdown menu.", ephemeral=True)
            
        self.selected_item = select_menu.values[0]
        max_quantity = self.creator_inventory['items'].get(self.selected_item, 0)
        
        if max_quantity > 1:
            await inter.response.send_modal(
                title=f"Select Quantity for {self.selected_item}",
                custom_id=f"quantity_modal_{inter.id}", 
                components=[
                    disnake.ui.TextInput(
                        label="Quantity to stake (1 or more)",
                        placeholder=f"Max quantity: {max_quantity}",
                        custom_id="stake_quantity",
                        style=disnake.TextInputStyle.short,
                        min_length=1,
                        max_length=len(str(max_quantity))
                    )
                ]
            )
        else:
            self.selected_quantity = 1
            await self._update_to_side_selection(inter)

    async def _update_to_side_selection(self, inter: disnake.ApplicationCommandInteraction):
        item_data = self.item_registry.get(self.selected_item, {'value': 0})
        self.selected_value = item_data['value'] * self.selected_quantity

        self.clear_items()
        self.add_item(disnake.ui.Button(label="🟠 Orange Coin", style=disnake.ButtonStyle.danger, custom_id="side_orange", row=0))
        self.add_item(disnake.ui.Button(label="⚪ Grey Coin", style=disnake.ButtonStyle.secondary, custom_id="side_grey", row=0))
        
        embed = disnake.Embed(
            title="🟡 Choose Your Coin Side ⚪",
            description=f"Staking **{self.selected_quantity}x {self.selected_item}**\nTotal Value: **{self.selected_value:,}**",
            color=disnake.Color.yellow()
        )

        await inter.response.edit_message(embed=embed, view=self)

    async def _finalize_match_creation(self, inter: disnake.MessageInteraction, side: str):
        data = load_data()
        
        # 1. Deduct item from creator's inventory
        creator_inv = get_user_inventory(self.creator_id, data)
        creator_inv['items'][self.selected_item] -= self.selected_quantity
        if creator_inv['items'][self.selected_item] <= 0:
            del creator_inv['items'][self.selected_item]
        creator_inv['total_value'] -= self.selected_value
        
        # 2. Create a unique match ID
        import uuid
        match_id = str(uuid.uuid4())[:8]
        
        # 3. Create the match document in JSON
        match_data = {
            'creator_id': str(self.creator_id),
            'opponent_id': None,
            'status': 'open',
            'creator_item': self.selected_item,
            'creator_quantity': self.selected_quantity,
            'creator_side': side,
            'creator_value': self.selected_value,
            'message_id': str(inter.message.id) 
        }
        data['coin_flips'][match_id] = match_data
        save_data(data)
        
        # 4. Update the view for joining
        self.clear_items()
        self.add_item(disnake.ui.Button(label=f"💰 Join Match {match_id}", style=disnake.ButtonStyle.green, custom_id=f"join_match_{match_id}"))

        embed = disnake.Embed(
            title="🎯 COINFLIP: Open Match Awaiting Opponent",
            description=f"Created by: {inter.author.mention}\nSide Chosen: **{side}**\n\nStaked: **{self.selected_quantity}x {self.selected_item}** (Value: **{self.selected_value:,}**)",
            color=disnake.Color.blue()
        )
        embed.set_footer(text=f"Match ID: {match_id} | Opponent needs a similar value item to join.")
        
        await inter.response.edit_message(embed=embed, view=self)


    @disnake.ui.button(label="🟠 Orange Coin", style=disnake.ButtonStyle.danger, custom_id="side_orange", row=1)
    async def choose_orange(self, button: disnake.ui.Button, inter: disnake.MessageInteraction):
        await self._finalize_match_creation(inter, "Orange")

    @disnake.ui.button(label="⚪ Grey Coin", style=disnake.ButtonStyle.secondary, custom_id="side_grey", row=1)
    async def choose_grey(self, button: disnake.ui.Button, inter: disnake.MessageInteraction):
        await self._finalize_match_creation(inter, "Grey")


@bot.slash_command(name="coinflip", description="Start a new Jailbreak item coinflip game.")
async def coinflip_start(inter: disnake.ApplicationCommandInteraction):
    if inter.channel_id != COIN_FLIP_CHANNEL_ID and COIN_FLIP_CHANNEL_ID != 0:
        return await inter.response.send_message(f"Please use this command in the dedicated coinflip channel <#{COIN_FLIP_CHANNEL_ID}>.", ephemeral=True)

    await inter.response.defer(ephemeral=True)

    data = load_data()
    user_inventory = get_user_inventory(inter.author.id, data)
    
    if not user_inventory['items']:
        return await inter.edit_original_response("❌ Your bot inventory is empty! Please `/deposit` items first.")

    embed = disnake.Embed(
        title="🪙 New Coinflip Match Setup",
        description="Please select the item you wish to stake from your inventory below, and then confirm the quantity.",
        color=disnake.Color.purple()
    )
    
    view = CoinflipView(inter.author.id, user_inventory, data['item_registry'])
    await inter.edit_original_response(embed=embed, view=view)


@bot.event
async def on_modal_submit(inter: disnake.ModalInteraction):
    if not inter.custom_id.startswith("quantity_modal_"):
        return

    try:
        quantity = int(inter.text_values["stake_quantity"])
    except ValueError:
        return await inter.response.send_message("❌ Quantity must be a valid number.", ephemeral=True)
    
    try:
        data = load_data()
        view = CoinflipView(inter.author.id, get_user_inventory(inter.author.id, data), data['item_registry'])
        
        message = await inter.channel.fetch_message(inter.message.id)
        select_menu = disnake.utils.get(message.components[0].components, custom_id="coinflip_item_select")
        if select_menu and select_menu.values:
             view.selected_item = select_menu.values[0]

        max_quantity = view.creator_inventory['items'].get(view.selected_item, 0)
    
        if not view.selected_item or not 1 <= quantity <= max_quantity:
             return await inter.response.send_message(f"❌ Invalid quantity or item selection. Check your inventory.", ephemeral=True)
            
        view.selected_quantity = quantity
        await view._update_to_side_selection(inter)

    except Exception as e:
        print(f"Error handling modal submission: {e}")
        await inter.response.send_message("❌ An internal error occurred while processing the quantity.", ephemeral=True)

@bot.event
async def on_button_click(inter: disnake.MessageInteraction):
    if inter.component.custom_id.startswith("join_match_"):
        match_id = inter.component.custom_id.split("_")[2]
        data = load_data()
        match_data = data['coin_flips'].get(match_id)
        
        if not match_data:
            return await inter.response.send_message("❌ This match does not exist or has expired.", ephemeral=True)
            
        if inter.author.id == int(match_data['creator_id']):
             return await inter.response.send_message("You cannot join your own match!", ephemeral=True)
             
        if match_data.get('opponent_id'):
             return await inter.response.send_message("❌ This match already has an opponent.", ephemeral=True)

        await inter.response.send_message(
            f"You are attempting to join Match **{match_id}**! The full join, item selection, and flip logic will go here.",
            ephemeral=True
        )

@bot.event
async def on_ready():
    print(f'Logged in as {bot.user} (ID: {bot.user.id})')
    print('Slash commands synced.')
    print(f'Bot data is stored in {DATA_FILE}.')


# --- Final Bot Execution (Reads token from Pella Panel) ---
import os
# The name of the environment variable we set in the panel (DISCORD_TOKEN)
BOT_TOKEN = os.environ.get('DISCORD_TOKEN') 

if BOT_TOKEN:
    print("Starting Discord bot...")
    bot.run(BOT_TOKEN)
else:
    print("CRITICAL ERROR: DISCORD_TOKEN not found in environment variables. Did you set the DISCORD_TOKEN Key/Value pair in your hosting panel?")
