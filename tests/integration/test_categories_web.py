"""Deleting a category, editing its group, and the explicit "Não categorizado" chip."""

import datetime as dt
import json
import re

from fastapi.testclient import TestClient
from test_web import HX, setup_accounts

from financas.container import Container
from html_text import visible

TODAY = dt.date.today()


def category(container: Container, slug: str):
    with container.uow as work:
        found = work.categories.get_by_slug(slug)
    assert found
    return found


def make_category(client: TestClient, container: Container, name: str = "Pets"):
    client.post("/categories", data={"name": name, "group": "non_essential", "kind": "expense"})
    with container.uow as work:
        return next(c for c in work.categories.list_all() if c.name == name)


def spend(client: TestClient, account: str, category_id: str, description: str = "Ração"):
    done = client.post(
        "/entries",
        data={
            "kind": "expense",
            "account_id": account,
            "date": TODAY.isoformat(),
            "amount": "50,00",
            "description": description,
            "category_id": category_id,
        },
    )
    assert done.status_code == 303


def test_the_dialog_of_an_unused_category_is_a_simple_confirmation(
    client: TestClient, container: Container
) -> None:
    pets = make_category(client, container)
    page = client.get(f"/categories/{pets.id}/delete-dialog", headers=HX).text
    assert 'data-scenario="empty"' in page and "Tem certeza que deseja excluir a categoria" in page
    assert "<strong>Pets</strong>" in page and "radio" not in page and "<html" not in page
    assert ">Cancelar<" in page and ">Excluir<" in page
    assert f"/categories/{pets.id}/delete-dialog" in client.get("/categories").text  # the trigger


def test_the_dialog_of_a_category_in_use_counts_and_offers_both_choices(
    client: TestClient, container: Container
) -> None:
    checking, _ = setup_accounts(client, container)
    pets = make_category(client, container)
    spend(client, checking, pets.id)
    spend(client, checking, pets.id, "Areia")
    page = client.get(f"/categories/{pets.id}/delete-dialog", headers=HX).text
    assert 'data-scenario="in-use"' in page and "<strong>2 lançamentos</strong>" in page
    assert "Mover lançamentos para outra categoria" in page
    assert "Deixar como “Não categorizado” (desvincular)" in page
    assert (
        'name="replacement_id"' in page
        and ">Alimentação<" in page
        and '<option value="' + pets.id not in page
    )
    assert "Confirmar e excluir" in page


def test_deleting_an_unused_category_removes_the_row_and_says_so(
    client: TestClient, container: Container
) -> None:
    pets = make_category(client, container)
    done = client.post(f"/categories/{pets.id}/delete", headers=HX)
    assert done.status_code == 200 and done.text == ""  # an empty swap removes the row
    assert json.loads(done.headers["hx-trigger"])["fp:notice"] == "Categoria excluída com sucesso."
    with container.uow as work:
        assert work.categories.get(pets.id) is None
    assert pets.id not in client.get("/categories").text


def test_deleting_with_a_replacement_moves_the_entries(
    client: TestClient, container: Container
) -> None:
    checking, _ = setup_accounts(client, container)
    pets, food = make_category(client, container), category(container, "food")
    spend(client, checking, pets.id)
    done = client.post(
        f"/categories/{pets.id}/delete",
        data={"mode": "move", "replacement_id": food.id},
        headers=HX,
    )
    assert done.status_code == 200
    with container.uow as work:
        (entry,) = work.transactions.list_by_account(checking)
        assert work.categories.get(pets.id) is None
    assert entry.category_id == food.id


def test_moving_without_choosing_a_category_asks_again(
    client: TestClient, container: Container
) -> None:
    checking, _ = setup_accounts(client, container)
    pets = make_category(client, container)
    spend(client, checking, pets.id)
    again = client.post(f"/categories/{pets.id}/delete", data={"mode": "move"}, headers=HX)
    assert again.status_code == 200 and "Escolha a categoria que vai receber" in again.text
    with container.uow as work:
        assert work.categories.get(pets.id) is not None  # nothing happened


def test_unassigning_leaves_the_entries_as_nao_categorizado_with_a_visible_chip(
    client: TestClient, container: Container
) -> None:
    checking, _ = setup_accounts(client, container)
    pets = make_category(client, container)
    spend(client, checking, pets.id)
    client.post(f"/categories/{pets.id}/delete", data={"mode": "unassign"}, headers=HX)
    with container.uow as work:
        (entry,) = work.transactions.list_by_account(checking)
    assert entry.category_id == category(container, "uncategorized").id
    page = client.get("/entries").text
    assert page.count("data-uncategorized") == 1 and "Não categorizado" in visible(page)
    # the filter finds them under the same name
    uncategorized = category(container, "uncategorized")
    listed = client.get(f"/entries?category={uncategorized.id}").text
    assert "data-uncategorized" in listed


def test_the_system_categories_cannot_be_deleted(client: TestClient, container: Container) -> None:
    transfer = category(container, "transfer")
    dialog = client.get(f"/categories/{transfer.id}/delete-dialog", headers=HX).text
    assert "não pode ser excluída" in dialog and "Confirmar e excluir" not in dialog
    refused = client.post(f"/categories/{transfer.id}/delete", headers=HX)
    assert "não pode ser excluída" in refused.text
    assert category(container, "transfer").id == transfer.id


def test_the_group_can_be_changed_inline_and_only_to_a_group_of_its_kind(
    client: TestClient, container: Container
) -> None:
    pets = make_category(client, container)
    page = client.get("/categories").text
    row = page.split(f'id="cat-{pets.id}"')[1].split("</tr>")[0]
    assert 'value="essential"' in row and 'value="income"' not in row  # an expense category
    done = client.post(f"/categories/{pets.id}/group", data={"group": "essential"}, headers=HX)
    assert done.status_code == 200 and 'value="essential" selected' in done.text
    assert json.loads(done.headers["hx-trigger"])["fp:notice"] == "Grupo da categoria atualizado."
    with container.uow as work:
        stored = work.categories.get(pets.id)
    assert stored and stored.group.value == "essential"
    bad = client.post(f"/categories/{pets.id}/group", data={"group": "income"}, headers=HX)
    assert "não combina" in json.loads(bad.headers["hx-trigger"])["fp:notice"]
    with container.uow as work:
        assert (still := work.categories.get(pets.id)) and still.group.value == "essential"
    assert re.search(r"cat-" + pets.id, client.get("/categories").text)
