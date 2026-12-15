import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { expect, test, vi } from 'vitest';
import { AccountForm } from '../src/app/AccountForm';
import i18n from '../src/locales';

test('удаление требует пароль и отдельное подтверждение', async () => {
  await i18n.changeLanguage('ru');
  const submit = vi.fn(async () => false);
  const user = userEvent.setup();
  render(<AccountForm mode='delete' profile={null} disabled={false} onSubmit={submit} choose={()=>{}}/>);
  const button = screen.getByRole('button', {name:'Удалить аккаунт'});
  expect(button).toBeDisabled();
  await user.click(screen.getByRole('checkbox'));
  await user.type(screen.getByLabelText('Текущий пароль'), 'Synthetic phrase for deletion 2026');
  await user.click(button);
  expect(submit).toHaveBeenCalledOnce();
});
