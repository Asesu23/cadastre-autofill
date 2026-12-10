import keyboard
import openpyxl
import pyautogui

from engine import NotFound


def run(control, path, nf, nl, cl):
    nl = nl + 1

    workbook = openpyxl.load_workbook(path, data_only=True)

    sheet = workbook["Лист1"]

    control.wait_for_start()
    press = 1

    kef = 1

    def tm_sl():
        control.sleep(0.1*kef)

    indexs = 1

    def here():
        nonlocal indexs
        control.report(f"Квартира {i3}, шаг {indexs}")
        indexs = indexs + 1

    for i3 in range(nf, nl):
        here()
        pyautogui.click(1205, 250)
        tm_sl()
        here()
        pyautogui.click(1025, 404)
        tm_sl()
        found = False
        for i in range(1, cl):
            cell_value = sheet.cell(row=i, column=3).value
            if cell_value == i3:
                found = True
                cell_valuer = sheet.cell(row=i, column=3).row
                cell_valuec = sheet.cell(row=i, column=3).column
                cell_valuec = cell_valuec + 3
                cell_value = sheet.cell(row=cell_valuer, column=cell_valuec).value
                while cell_value == None:
                    cell_valuer = cell_valuer + 1
                    cell_value = sheet.cell(row=cell_valuer, column=cell_valuec).value
                    cell_it_row = sheet.cell(row=cell_valuer, column=cell_valuec).row
                    cell_it_column = sheet.cell(row=cell_valuer, column=cell_valuec).column
                cell_value = round(cell_value, 1)
                cell_v  = cell_value
                cell_a = str(cell_v)
                cell_a = cell_a.replace(".", ",")
                cell_value = str(cell_value)
                cell_pgr = cell_value[0]
                cell_pgr = '0,' + cell_pgr
        if not found:
            raise NotFound(f"Квартира {i3} не найдена в таблице. Проверьте номер и последнюю строку поиска.")
        keyboard.write(cell_a)
        tm_sl()
        here()
        pyautogui.click(1228, 406)
        tm_sl()
        keyboard.write(cell_pgr)
        tm_sl()
        here()
        pyautogui.click(1268, 433)
        tm_sl()
        here()
        pyautogui.click(1059, 594)
        tm_sl()
        i4 = str(i3)
        keyboard.write(i4)
        here()
        pyautogui.click(1123, 859)
        tm_sl()
        here()
        pyautogui.click(1271, 535)
        tm_sl()
        here()
        pyautogui.click(1201, 569)
        tm_sl()
        here()
        pyautogui.click(1201, 569)
        tm_sl()
        here()
        pyautogui.click(1192, 580)
        tm_sl()
        here()
        pyautogui.click(1150, 707)
        tm_sl()
        here()
        pyautogui.click(692, 443)
        tm_sl()
        here()
        pyautogui.click(1209, 324)
        tm_sl()
        here()
        pyautogui.click(948, 500)
        tm_sl()
        pyautogui.press('Down', presses=press, interval=0.001)
        press = press + 1
        tm_sl()
        pyautogui.press('enter')
        tm_sl()
        here()
        pyautogui.click(954, 470)
        tm_sl()
        cell_it_row = cell_it_row - 1
        cell_it_column = cell_it_column - 2
        cell_it_v_l = sheet.cell(row=cell_it_row, column=cell_it_column).value
        cell_it_v_li = int(cell_it_v_l)
        cell_it_row_l2 = cell_it_row - cell_it_v_li + 1
        cell_it_v_f = sheet.cell(row=cell_it_row_l2, column=cell_it_column).value
        cell_it_v_l = str(cell_it_v_l)
        cell_it_v_f = str(cell_it_v_f)
        cell_it_res = cell_it_v_f + '-' + cell_it_v_l
        keyboard.write(cell_it_res)
        tm_sl()
        pyautogui.press('enter')
        tm_sl()
        here()
        pyautogui.click(1164, 707)
