/**
 * Components and hooks shared by the pages and the location panel.
 */
import {
  ActionIcon,
  Alert,
  Anchor,
  Badge,
  Button,
  Checkbox,
  Group,
  HoverCard,
  Image,
  Select,
  Table,
  Text,
  Tooltip
} from '@mantine/core';
import { notifications } from '@mantine/notifications';
import { IconPlus, IconRefresh } from '@tabler/icons-react';
import { type ReactNode, useEffect, useMemo, useRef, useState } from 'react';

import type { InvenTreePluginContext } from '@inventreedb/ui';

import {
  type LocationRef,
  type Price,
  type Status,
  type StockRow,
  api,
  errorMessage,
  isCancel,
  paths,
  toLocationRef
} from './api';

// ---------------------------------------------------------------- hooks

/** A value which only changes after it has been stable for `delay` ms. */
export function useDebounced<T>(value: T, delay = 250): T {
  const [debounced, setDebounced] = useState(value);

  useEffect(() => {
    const timer = window.setTimeout(() => setDebounced(value), delay);
    return () => window.clearTimeout(timer);
  }, [value, delay]);

  return debounced;
}

/** useState, persisted in localStorage. */
export function useStoredState<T>(key: string, initial: T): [T, (value: T | ((old: T) => T)) => void] {
  const storageKey = `cards-mtg:${key}`;

  const [value, setValue] = useState<T>(() => {
    try {
      const stored = window.localStorage.getItem(storageKey);
      return stored === null ? initial : (JSON.parse(stored) as T);
    } catch {
      return initial;
    }
  });

  useEffect(() => {
    try {
      window.localStorage.setItem(storageKey, JSON.stringify(value));
    } catch {
      // Storage full or disabled: keep the value in memory only
    }
  }, [storageKey, value]);

  return [value, setValue];
}

/** Load the plugin status once. */
export function useStatus(ctx: InvenTreePluginContext) {
  const [status, setStatus] = useState<Status | null>(null);
  const [error, setError] = useState<string>('');

  const reload = () =>
    api
      .status(ctx)
      .then((data) => {
        setStatus(data);
        setError('');
      })
      .catch((err) => setError(errorMessage(err)));

  useEffect(() => {
    reload();
  }, []);

  return { status, error, reload };
}

// ---------------------------------------------------------------- formatting

export function formatPrice(value: string | number | null | undefined, currency = 'EUR'): string {
  if (value === null || value === undefined || value === '') return '–';

  const number = typeof value === 'number' ? value : Number.parseFloat(value);

  if (!Number.isFinite(number)) return '–';

  try {
    return new Intl.NumberFormat(undefined, { style: 'currency', currency }).format(number);
  } catch {
    return `${number.toFixed(2)} ${currency}`;
  }
}

export function formatQuantity(value: number): string {
  return Number.isInteger(value) ? String(value) : value.toFixed(2);
}

export function formatDate(value: string | null | undefined): string {
  if (!value) return '';

  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleDateString();
}

export const FINISH_LABELS: Record<string, string> = {
  nonfoil: 'Non-foil',
  foil: 'Foil',
  etched: 'Etched'
};

export const RARITY_COLORS: Record<string, string> = {
  common: 'gray',
  uncommon: 'blue',
  rare: 'yellow',
  mythic: 'orange',
  special: 'grape',
  bonus: 'grape'
};

const METRIC_LABELS: Record<string, string> = {
  avg30: '30-day average',
  avg7: '7-day average',
  avg1: '1-day average',
  avg: 'average sell price',
  trend: 'trend price',
  low: 'lowest price'
};

export function notifySuccess(title: string, message: ReactNode) {
  notifications.show({ title, message, color: 'green' });
}

export function notifyError(title: string, error: any) {
  if (isCancel(error)) return;
  notifications.show({ title, message: errorMessage(error), color: 'red', autoClose: 8000 });
}

// ---------------------------------------------------------------- small components

/** Set symbol (Scryfall SVG), tinted for dark mode. */
export function SetIcon({
  url,
  title,
  size = 18,
  dark = false
}: {
  url: string;
  title?: string;
  size?: number;
  dark?: boolean;
}) {
  if (!url) return null;

  return (
    <img
      src={url}
      alt={title || ''}
      title={title}
      width={size}
      height={size}
      style={{ objectFit: 'contain', verticalAlign: 'middle', filter: dark ? 'invert(1)' : 'none' }}
      loading='lazy'
    />
  );
}

/** Mana cost with the Scryfall card symbols, e.g. "{2}{U} // {U}{U}". */
export function ManaCost({ cost, size = 16 }: { cost: string; size?: number }) {
  if (!cost) return null;

  const parts = cost.split(/(\{[^}]+\})/).filter((p) => p !== '');

  return (
    <span style={{ display: 'inline-flex', alignItems: 'center', gap: 1, flexWrap: 'wrap' }}>
      {parts.map((part, index) => {
        const match = /^\{([^}]+)\}$/.exec(part);

        if (!match) {
          return (
            <span key={index} style={{ margin: '0 4px' }}>
              {part.trim()}
            </span>
          );
        }

        const symbol = match[1].replace(/\//g, '').toUpperCase();

        return (
          <img
            key={index}
            src={`https://svgs.scryfall.io/card-symbols/${encodeURIComponent(symbol)}.svg`}
            alt={part}
            title={part}
            width={size}
            height={size}
            loading='lazy'
          />
        );
      })}
    </span>
  );
}

/** A Cardmarket price, with the metric used in the tooltip. */
export function PriceTag({ price, label }: { price: Price | null | undefined; label?: string }) {
  if (!price) {
    return (
      <Badge variant='outline' color='gray' size='sm'>
        {label ? `${label}: ` : ''}no price
      </Badge>
    );
  }

  // Marked with * when the configured metric was not available
  const fallback = price.fallback;
  const source = price.source === 'cardmarket' ? 'Cardmarket' : 'Scryfall (Cardmarket trend)';

  return (
    <Tooltip
      label={`${source}, ${METRIC_LABELS[price.metric] || price.metric}${
        price.guide_date ? ` (${formatDate(price.guide_date)})` : ''
      }`}
      withArrow
    >
      <Badge variant={fallback ? 'outline' : 'light'} color='teal' size='sm' style={{ textTransform: 'none' }}>
        {label ? `${label}: ` : ''}
        {formatPrice(price.value, price.currency)}
        {fallback ? '*' : ''}
      </Badge>
    </Tooltip>
  );
}

/** Link to an InvenTree page, handled by the router (no page reload). */
export function InternalLink({
  ctx,
  to,
  children
}: {
  ctx: InvenTreePluginContext;
  to: string;
  children: ReactNode;
}) {
  return (
    <Anchor
      href={`/web${to}`}
      size='sm'
      onClick={(event) => {
        if (event.ctrlKey || event.metaKey || event.shiftKey || event.button !== 0) return;
        event.preventDefault();
        ctx.navigate(to);
      }}
    >
      {children}
    </Anchor>
  );
}

// ---------------------------------------------------------------- location picker

type LocationOption = LocationRef & { structural: boolean };

/**
 * Searchable stock location picker, with a "new location" button.
 * Structural locations can only be picked when `allowStructural` is set (e.g. as a filter).
 */
export function LocationSelect({
  ctx,
  value,
  onChange,
  label,
  placeholder = 'Search locations…',
  allowStructural = false,
  allowCreate = true,
  clearable = true,
  required = false,
  w
}: {
  ctx: InvenTreePluginContext;
  value: LocationRef | null;
  onChange: (value: LocationRef | null) => void;
  label?: string;
  placeholder?: string;
  allowStructural?: boolean;
  allowCreate?: boolean;
  clearable?: boolean;
  required?: boolean;
  w?: number | string;
}) {
  const [search, setSearch] = useState('');
  const [options, setOptions] = useState<LocationOption[]>([]);
  const query = useDebounced(search, 250);

  useEffect(() => {
    // The search box shows the selected path: do not search for it
    if (value && query === value.pathstring) return;

    const controller = new AbortController();

    api
      .searchLocations(ctx, query, controller.signal)
      .then(setOptions)
      .catch((err) => {
        if (!isCancel(err)) setOptions([]);
      });

    return () => controller.abort();
  }, [query]);

  const data = useMemo(() => {
    const all = [...options];

    if (value && !all.some((o) => o.pk === value.pk)) {
      all.unshift({ ...value, structural: false });
    }

    return all.map((o) => ({
      value: String(o.pk),
      label: o.pathstring,
      disabled: o.structural && !allowStructural && o.pk !== value?.pk
    }));
  }, [options, value, allowStructural]);

  const create = () => {
    ctx.forms.openCreate({
      url: '/api/stock/location/',
      title: 'New stock location',
      fields: {
        parent: { value: value?.pk ?? undefined },
        name: {},
        description: {},
        location_type: {}
      },
      successMessage: 'Location created',
      onFormSuccess: (data: any) => onChange(toLocationRef(data))
    });
  };

  return (
    <Group gap={4} align='flex-end' wrap='nowrap' w={w}>
      <Select
        label={label}
        placeholder={placeholder}
        data={data}
        value={value ? String(value.pk) : null}
        searchable
        clearable={clearable}
        required={required}
        searchValue={search}
        onSearchChange={setSearch}
        filter={({ options }) => options}
        nothingFoundMessage='No locations found'
        onChange={(pk) => {
          if (!pk) {
            onChange(null);
            return;
          }

          const option = options.find((o) => String(o.pk) === pk);

          if (option) onChange({ pk: option.pk, name: option.name, pathstring: option.pathstring });
        }}
        style={{ flex: 1 }}
        comboboxProps={{ withinPortal: true }}
      />
      {allowCreate && (
        <Tooltip label='New location' withArrow>
          <ActionIcon variant='light' size='lg' onClick={create} aria-label='New location'>
            <IconPlus size={18} />
          </ActionIcon>
        </Tooltip>
      )}
    </Group>
  );
}

// ---------------------------------------------------------------- status banners

/** Warnings about missing setup / price data, with staff actions. */
export function StatusBanner({
  ctx,
  status,
  onChanged
}: {
  ctx: InvenTreePluginContext;
  status: Status;
  onChanged: () => void;
}) {
  const [busy, setBusy] = useState(false);

  const refresh = () => {
    setBusy(true);

    api
      .refreshPrices(ctx)
      .then((result) => {
        notifySuccess(
          'Price download started',
          result.background
            ? 'The background worker is downloading the Cardmarket price guide.'
            : 'The Cardmarket price guide was downloaded.'
        );
        onChanged();
      })
      .catch((err) => notifyError('Price download failed', err))
      .finally(() => setBusy(false));
  };

  if (status.prices.available) return null;

  return (
    <Alert color='yellow' title='No Cardmarket price data yet'>
      <Group justify='space-between'>
        <Text size='sm'>
          The daily Cardmarket price guide has not been downloaded. Cards can still be added
          (with Scryfall's Cardmarket trend price); prices are updated after the download.
        </Text>
        {status.permissions.is_staff && (
          <Button size='xs' leftSection={<IconRefresh size={14} />} loading={busy} onClick={refresh}>
            Download now
          </Button>
        )}
      </Group>
    </Alert>
  );
}

// ---------------------------------------------------------------- stock table

export function CardThumbnail({ row, size = 36 }: { row: StockRow; size?: number }) {
  const thumb = row.part.thumbnail || row.part.image;

  if (!thumb) return <div style={{ width: size, height: size * 1.4 }} />;

  return (
    <HoverCard openDelay={250} position='right' withinPortal shadow='md'>
      <HoverCard.Target>
        <Image
          src={thumb}
          w={size}
          h={size * 1.4}
          fit='contain'
          radius='xs'
          alt={row.part.name}
        />
      </HoverCard.Target>
      <HoverCard.Dropdown p={4}>
        <Image src={row.part.image || thumb} w={250} radius='md' alt={row.part.name} />
      </HoverCard.Dropdown>
    </HoverCard>
  );
}

export function StockDescription({ ctx, row }: { ctx: InvenTreePluginContext; row: StockRow }) {
  const part = row.part;

  return (
    <div>
      <InternalLink ctx={ctx} to={paths.part(part.pk)}>
        {part.kind === 'printing' ? part.card_name : part.name}
      </InternalLink>
      <Group gap={6}>
        {part.kind === 'printing' && (
          <Text size='xs' c='dimmed'>
            {part.set.toUpperCase()} #{part.collector_number}
          </Text>
        )}
        {part.finish && part.finish !== 'nonfoil' && (
          <Badge size='xs' variant='gradient' gradient={{ from: 'grape', to: 'cyan', deg: 90 }}>
            {FINISH_LABELS[part.finish] || part.finish}
          </Badge>
        )}
        {part.kind === 'sealed' && (
          <Badge size='xs' variant='light' color='gray'>
            Sealed
          </Badge>
        )}
        {part.rarity && (
          <Badge size='xs' variant='dot' color={RARITY_COLORS[part.rarity] || 'gray'}>
            {part.rarity}
          </Badge>
        )}
      </Group>
    </div>
  );
}

/**
 * Table of MtG stock items, with optional row selection and a custom action column.
 */
export function StockTable({
  ctx,
  rows,
  showLocation = true,
  selected,
  onSelect,
  actions,
  empty = 'No cards found'
}: {
  ctx: InvenTreePluginContext;
  rows: StockRow[];
  showLocation?: boolean;
  selected?: Set<number>;
  onSelect?: (pks: number[], checked: boolean) => void;
  actions?: (row: StockRow) => ReactNode;
  empty?: string;
}) {
  const allSelected = !!selected && rows.length > 0 && rows.every((r) => selected.has(r.pk));
  const someSelected = !!selected && rows.some((r) => selected.has(r.pk));

  return (
    <Table.ScrollContainer minWidth={600}>
      <Table striped highlightOnHover verticalSpacing={4}>
        <Table.Thead>
          <Table.Tr>
            {selected && onSelect && (
              <Table.Th w={32}>
                <Checkbox
                  aria-label='Select all'
                  checked={allSelected}
                  indeterminate={someSelected && !allSelected}
                  onChange={(event) => onSelect(rows.map((r) => r.pk), event.currentTarget.checked)}
                />
              </Table.Th>
            )}
            <Table.Th w={44} />
            <Table.Th>Card</Table.Th>
            <Table.Th>Condition</Table.Th>
            {showLocation && <Table.Th>Location</Table.Th>}
            <Table.Th ta='right'>Qty</Table.Th>
            <Table.Th ta='right'>Price</Table.Th>
            {actions && <Table.Th />}
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {rows.length === 0 && (
            <Table.Tr>
              <Table.Td colSpan={8}>
                <Text c='dimmed' size='sm' ta='center' py='md'>
                  {empty}
                </Text>
              </Table.Td>
            </Table.Tr>
          )}
          {rows.map((row) => (
            <Table.Tr key={row.pk}>
              {selected && onSelect && (
                <Table.Td>
                  <Checkbox
                    aria-label='Select'
                    checked={selected.has(row.pk)}
                    onChange={(event) => onSelect([row.pk], event.currentTarget.checked)}
                  />
                </Table.Td>
              )}
              <Table.Td>
                <CardThumbnail row={row} />
              </Table.Td>
              <Table.Td>
                <StockDescription ctx={ctx} row={row} />
              </Table.Td>
              <Table.Td>
                <Text size='sm'>
                  {row.condition}
                  {row.language ? ` · ${row.language}` : ''}
                </Text>
              </Table.Td>
              {showLocation && (
                <Table.Td>
                  {row.location && (
                    <InternalLink ctx={ctx} to={paths.location(row.location.pk)}>
                      {row.location.pathstring}
                    </InternalLink>
                  )}
                </Table.Td>
              )}
              <Table.Td ta='right'>
                <InternalLink ctx={ctx} to={paths.stockItem(row.pk)}>
                  {formatQuantity(row.quantity)}
                </InternalLink>
              </Table.Td>
              <Table.Td ta='right'>
                <Text size='sm'>{formatPrice(row.unit_price, row.currency)}</Text>
              </Table.Td>
              {actions && <Table.Td ta='right'>{actions(row)}</Table.Td>}
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
    </Table.ScrollContainer>
  );
}

/** Keep the latest value of a callback in a ref (for timers / event handlers). */
export function useLatest<T>(value: T) {
  const ref = useRef(value);
  ref.current = value;
  return ref;
}
